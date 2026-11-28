import json
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST
from .models import ChatRoom, Message, RoomKeyEnvelope, UserPublicKey
from .signals import STAFF_ROLES, sync_user_chat_rooms

User = get_user_model()


@login_required
def chat_dashboard(request):
    user = request.user
    if not user.company:
        return render(request, 'chat/dashboard.html', {'no_company': True})

    sync_user_chat_rooms(user)

    group_rooms = ChatRoom.objects.filter(
        company=user.company,
        room_type__in=['ALL_STAFF', 'MANAGERS'],
        participants=user,
    ).order_by('room_type')

    staff_members = User.objects.filter(
        company=user.company,
        role__in=STAFF_ROLES,
        is_active=True,
    ).exclude(id=user.id).order_by('role', 'first_name', 'username')

    return render(request, 'chat/dashboard.html', {
        'group_rooms': group_rooms,
        'staff_members': staff_members,
        'current_user': user,
    })


@login_required
def get_or_create_dm(request, user_id):
    user = request.user
    target = get_object_or_404(User, id=user_id, company=user.company, is_active=True)

    room = (
        ChatRoom.objects.filter(company=user.company, room_type='DIRECT', participants=user)
        .filter(participants=target)
        .first()
    )

    if not room:
        room = ChatRoom.objects.create(
            company=user.company,
            name=f"{user.username} & {target.username}",
            room_type='DIRECT',
        )
        room.participants.add(user, target)

    return JsonResponse({
        'room_id': str(room.id),
        'name': target.get_full_name() or target.username,
        'role': target.get_role_display(),
        'room_type': 'DIRECT',
        'target_user_id': target.id,
    })


@login_required
def room_messages(request, room_id):
    room = get_object_or_404(ChatRoom, id=room_id, participants=request.user)
    messages = room.messages.select_related('sender').all()

    data = [
        {
            'id': m.id,
            'sender_id': m.sender_id,
            'sender_name': m.sender.get_full_name() or m.sender.username,
            'sender_role': m.sender.role,
            'ciphertext': m.ciphertext,
            'iv': m.iv,
            'message_type': m.message_type,
            'attachment_url': m.attachment.url if m.attachment else '',
            'created_at': m.created_at.strftime('%I:%M %p'),
        }
        for m in messages
    ]

    return JsonResponse({
        'room_id': str(room.id),
        'room_name': room.name,
        'room_type': room.room_type,
        'member_count': room.participants.count(),
        'messages': data,
    })


@login_required
@require_POST
def upload_media(request, room_id):
    room = get_object_or_404(ChatRoom, id=room_id, participants=request.user)
    file_obj = request.FILES.get('file')
    message_type = request.POST.get('message_type', 'image')
    ciphertext = request.POST.get('ciphertext', '')
    iv = request.POST.get('iv', '')

    if not file_obj:
        return JsonResponse({'error': 'No file provided'}, status=400)

    msg = Message.objects.create(
        room=room,
        sender=request.user,
        ciphertext=ciphertext,
        iv=iv,
        message_type=message_type,
        attachment=file_obj,
    )

    return JsonResponse({
        'id': msg.id,
        'sender_id': msg.sender_id,
        'sender_name': msg.sender.get_full_name() or msg.sender.username,
        'sender_role': msg.sender.role,
        'ciphertext': msg.ciphertext,
        'iv': msg.iv,
        'message_type': msg.message_type,
        'attachment_url': msg.attachment.url if msg.attachment else '',
        'created_at': msg.created_at.strftime('%I:%M %p'),
    })


@login_required
@require_POST
def save_public_key(request):
    body = json.loads(request.body)
    jwk = body.get('public_key_jwk')
    if not jwk:
        return JsonResponse({'error': 'Missing key'}, status=400)

    UserPublicKey.objects.update_or_create(
        user=request.user,
        defaults={'public_key_jwk': jwk},
    )
    return JsonResponse({'status': 'ok'})


@login_required
def room_keys(request, room_id):
    room = get_object_or_404(ChatRoom, id=room_id, participants=request.user)

    if request.method == 'POST':
        body = json.loads(request.body)
        envelopes = body.get('envelopes', [])
        for item in envelopes:
            target_id = item.get('user_id')
            encrypted_key = item.get('encrypted_room_key')
            if target_id and encrypted_key:
                RoomKeyEnvelope.objects.update_or_create(
                    room=room,
                    user_id=target_id,
                    defaults={'encrypted_room_key': encrypted_key},
                )
        return JsonResponse({'status': 'ok'})

    participant_keys = list(
        UserPublicKey.objects.filter(user__in=room.participants.all()).values('user_id', 'public_key_jwk')
    )
    my_envelope = RoomKeyEnvelope.objects.filter(room=room, user=request.user).first()

    return JsonResponse({
        'participant_keys': participant_keys,
        'my_encrypted_room_key': my_envelope.encrypted_room_key if my_envelope else None,
    })