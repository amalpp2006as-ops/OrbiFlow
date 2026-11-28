from django.shortcuts import render, redirect
from django.contrib.auth import logout
from django.views.decorators.http import require_POST
from organization.models import CustomerRelationship
from accounts.forms import ProfileForm


import json
from django.http import JsonResponse
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.db.models import Q
import random

# ==================================
# PUBLIC WEBSITE PAGES
# ==================================

def home(request):
    return render(request, 'core/home.html')


def about(request):
    return render(request, 'core/about.html')


def services(request):
    return render(request, 'core/services.html')


def industries(request):
    return render(request, 'core/industries.html')


def projects(request):
    return render(request, 'core/projects.html')


def project_details(request):
    return render(request, 'core/project-details.html')


def careers(request):
    return render(request, 'core/careers.html')


def blog(request):
    return render(request, 'core/blog.html')


def blog_details(request):
    return render(request, 'core/blog-details.html')


def contact(request):
    return render(request, 'core/contact.html')


# ==================================
# DASHBOARDS & USER ACCOUNT
# ==================================

def owner_dashboard(request):
    if not request.user.is_authenticated:
        return redirect('login-page')

    if request.user.role != 'BUSINESS_OWNER':
        return redirect('dashboard-redirect')

    return render(request, 'core/dashboard/owner_dashboard.html')


def manager_dashboard(request):
    if not request.user.is_authenticated:
        return redirect('login-page')

    if request.user.role != 'MANAGER':
        return redirect('dashboard-redirect')

    return render(request, 'core/dashboard/manager_dashboard.html')


def employee_dashboard(request):
    if not request.user.is_authenticated:
        return redirect('login-page')

    if request.user.role != 'EMPLOYEE':
        return redirect('dashboard-redirect')

    return render(request, 'core/dashboard/employee_dashboard.html')


def customer_dashboard(request):
    if not request.user.is_authenticated:
        return redirect('login-page')

    if request.user.role != 'CUSTOMER':
        return redirect('dashboard-redirect')

    return render(request, 'core/dashboard/customer_dashboard.html')


def profile_page(request):
    if not request.user.is_authenticated:
        return redirect('login-page')

    user = request.user

    if request.method == 'POST':
        form = ProfileForm(
            request.POST,
            request.FILES,
            instance=user
        )

        if form.is_valid():
            form.save()
            return redirect('profile-page')

    else:
        form = ProfileForm(instance=user)

    customer_companies = []

    if user.role == 'CUSTOMER':
        customer_companies = CustomerRelationship.objects.filter(
            customer=user
        ).select_related('company')

    return render(request, 'core/dashboard/profile.html', {
        'form': form,
        'customer_companies': customer_companies
    })


@require_POST
def logout_view(request):
    logout(request)
    return redirect('login-page')

@login_required
@require_POST
def ai_assistant_chat(request):
    try:
        data = json.loads(request.body)
        message = data.get('message', '').strip().lower()
    except Exception:
        return JsonResponse({'reply': 'Invalid request.'}, status=400)

    if not message:
        return JsonResponse({'reply': 'Please type or say a question.'})

    user = request.user
    name = user.get_full_name() or user.username
    role = getattr(user, 'role', '')
    User = get_user_model()

    if any(w in message for w in ['good morning', 'morning']):
        return JsonResponse({'reply': random.choice([
            f"Good morning, {name}! Have a productive day ahead. How can I help you today?",
            f"Morning, {name}! Ready to tackle your workspace? What do you need?",
            f"Good morning! Hope your day is off to a great start, {name}. Ask me anything."
        ])})

    if any(w in message for w in ['good afternoon', 'afternoon']):
        return JsonResponse({'reply': random.choice([
            f"Good afternoon, {name}! How is your day going? What can I check for you?",
            f"Afternoon, {name}! Need an update on your workspace?",
            f"Good afternoon! Let me know what you'd like to review today."
        ])})

    if any(w in message for w in ['good evening', 'evening']):
        return JsonResponse({'reply': random.choice([
            f"Good evening, {name}! Wrapping things up? How can I assist?",
            f"Evening, {name}! Still going strong—what can I help you with?",
            f"Good evening! Ask me if you need a quick summary before signing off."
        ])})

    if any(w in message for w in ['good night', 'goodnight', 'gn']):
        return JsonResponse({'reply': random.choice([
            f"Good night, {name}! Get some good rest and see you tomorrow.",
            f"Sleep well, {name}! I'll be right here when you're back.",
            f"Good night! Take a well-deserved break, {name}."
        ])})

    if any(w in message for w in ['thank you', 'thanks', 'thx']):
        return JsonResponse({'reply': random.choice([
            "You're welcome! Let me know if you need anything else.",
            "Anytime! Happy to help.",
            "Glad I could help, " + name + "!"
        ])})

    if any(w in message for w in ['how are you', 'how r u', "what's up"]):
        return JsonResponse({'reply': random.choice([
            f"Doing great, {name}! Ready to help you with your workspace.",
            "All systems running smoothly! What can I look up for you?",
            f"I'm doing well, thanks for asking, {name}! How can I assist you?"
        ])})

    if any(w in message for w in ['who are you', 'your name']):
        return JsonResponse({'reply': random.choice([
            "I'm Orbi, your personal OrbiFlow workspace assistant.",
            "My name is Orbi! I help you check your workspace data safely and quickly.",
            "I'm Orbi—built right into OrbiFlow to assist you with your role."
        ])})

    if any(w in message for w in ['bye', 'goodbye', 'see you']):
        return JsonResponse({'reply': random.choice([
            f"Goodbye, {name}! Have a great time ahead.",
            f"See you later, {name}! Just tap my icon whenever you need me.",
            "Take care! Catch you next time."
        ])})

    if any(w in message for w in ['hi', 'hello', 'hey']):
        return JsonResponse({'reply': random.choice([
            f"Hey {name}! I'm Orbi. What can I help you with in your {role.replace('_', ' ').title()} workspace?",
            f"Hello {name}! Orbi here—ask me about your tasks, projects, or team.",
            f"Hi {name}! Ready when you are. What would you like to check?"
        ])})

    if role == 'BUSINESS_OWNER':
        company = user.company
        if not company:
            return JsonResponse({'reply': 'No company is linked to your account yet.'})

        if 'department' in message:
            from organization.models import Department
            depts = Department.objects.filter(company=company)
            names = [d.name for d in depts[:10]]
            return JsonResponse({
                'reply': f"Your company has {depts.count()} departments: {', '.join(names) if names else 'None yet'}."
            })

        if any(w in message for w in ['staff', 'employee', 'manager', 'team']):
            managers = User.objects.filter(company=company, role='MANAGER').count()
            employees = User.objects.filter(company=company, role='EMPLOYEE').count()
            return JsonResponse({
                'reply': f"You have {managers + employees} total staff members: {managers} Managers and {employees} Employees."
            })

        if 'customer' in message:
            customers = User.objects.filter(role='CUSTOMER').filter(
                Q(company=company) | Q(company__isnull=True)
            ).count()
            return JsonResponse({'reply': f"There are {customers} registered customer accounts."})

        if any(w in message for w in ['project', 'task', 'summary', 'report']):
            try:
                from projects.models import Project, Task
                p_count = Project.objects.filter(company=company).count()
                t_qs = Task.objects.filter(project__company=company)
                t_total = t_qs.count()
                t_done = t_qs.filter(status__in=['COMPLETED', 'DONE']).count()
                return JsonResponse({
                    'reply': f"Company overview: {p_count} projects, {t_total} total tasks, and {t_done} completed tasks."
                })
            except Exception:
                return JsonResponse({'reply': 'Project and task data is currently unavailable.'})

        return JsonResponse({'reply': random.choice([
            "As Business Owner, you can ask me about your departments, staff, customers, projects, or tasks.",
            "Try asking me for a company summary, department list, staff count, or customer count.",
            "I didn't catch a workspace query there—ask me about departments, staff, projects, or reports."
        ])})

    elif role == 'MANAGER':
        dept = user.department
        if not dept:
            return JsonResponse({'reply': 'You are not assigned to a department yet.'})

        if any(w in message for w in ['team', 'employee', 'member', 'staff']):
            members = User.objects.filter(department=dept, role='EMPLOYEE')
            names = [m.get_full_name() or m.username for m in members[:10]]
            return JsonResponse({
                'reply': f"Your department ({dept.name}) has {members.count()} employees: {', '.join(names) if names else 'None yet'}."
            })

        if any(w in message for w in ['project', 'task', 'summary']):
            try:
                from projects.models import Project, Task
                p_qs = Project.objects.filter(department=dept)
                t_qs = Task.objects.filter(project__department=dept)
                t_done = t_qs.filter(status__in=['COMPLETED', 'DONE']).count()
                return JsonResponse({
                    'reply': f"Department {dept.name}: {p_qs.count()} projects, {t_qs.count()} tasks ({t_done} completed)."
                })
            except Exception:
                return JsonResponse({'reply': f"You manage the {dept.name} department."})

        return JsonResponse({
            'reply': f"As Manager of {dept.name}, you can ask about your team members, department projects, or tasks."
        })

    elif role == 'EMPLOYEE':
        if any(w in message for w in ['task', 'work', 'todo', 'project', 'summary']):
            try:
                from projects.models import Task
                my_tasks = Task.objects.filter(assigned_to=user)
                total = my_tasks.count()
                done = my_tasks.filter(status__in=['COMPLETED', 'DONE']).count()
                pending = total - done
                return JsonResponse({
                    'reply': f"You have {total} assigned tasks: {done} completed and {pending} pending."
                })
            except Exception:
                return JsonResponse({'reply': 'Could not load your assigned tasks right now.'})

        if 'profile' in message or 'department' in message:
            dept_name = user.department.name if user.department else 'Unassigned'
            return JsonResponse({
                'reply': f"You are in the {dept_name} department. Designation: {user.designation or 'Not set'}."
            })

        return JsonResponse({
            'reply': "As an Employee, you can ask me about your assigned tasks, pending work, or your profile."
        })

    elif role == 'CUSTOMER':
        if any(w in message for w in ['project', 'order', 'status', 'summary']):
            try:
                from projects.models import Project
                my_projects = Project.objects.filter(customer=user)
                names = [p.name for p in my_projects[:5]]
                return JsonResponse({
                    'reply': f"You have {my_projects.count()} projects: {', '.join(names) if names else 'None yet'}."
                })
            except Exception:
                return JsonResponse({'reply': 'No active projects are linked to your account yet.'})

        return JsonResponse({
            'reply': "As a Customer, you can ask me about your projects and account status."
        })

    return JsonResponse({'reply': 'I can only answer questions related to your assigned role.'})