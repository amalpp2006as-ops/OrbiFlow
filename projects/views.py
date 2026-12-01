from datetime import date
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Count
from django.db.models.functions import TruncMonth
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from organization.models import CustomerRelationship, Department
from .decorators import customer_required, employee_company_required
from .forms import ProjectRequestForm
from .models import (
    Project,
    ProjectRequest,
    ProjectRequestActivity,
    ProjectRequestAttachment,
    Task,
)
from .utils import validate_project_attachments


def _get_manager_dept(user):
    if not user or not user.company:
        return user.department if user else None
    return user.department or Department.objects.filter(
        manager=user,
        company=user.company,
        is_active=True
    ).first()


@employee_company_required
def request_project(request):
    if request.method == 'POST':
        form = ProjectRequestForm(request.POST)
        uploaded_files = request.FILES.getlist('attachments')

        if form.is_valid():
            try:
                validate_project_attachments(uploaded_files)
            except ValidationError as error:
                messages.error(request, error.messages[0])
            else:
                with transaction.atomic():
                    project_request = form.save(commit=False)
                    project_request.company = request.user.company
                    project_request.requested_by = request.user

                    department = request.user.department
                    if department and department.company_id == request.user.company_id:
                        project_request.department = department

                    project_request.save()

                    for uploaded_file in uploaded_files:
                        ProjectRequestAttachment.objects.create(
                            project_request=project_request,
                            file=uploaded_file,
                            original_name=uploaded_file.name,
                            uploaded_by=request.user
                        )

                    ProjectRequestActivity.objects.create(
                        project_request=project_request,
                        performed_by=request.user,
                        action='SUBMITTED',
                        description='Project request submitted by employee.'
                    )

                messages.success(
                    request,
                    'Your project request has been submitted successfully.'
                )
                return redirect('projects:my-project-requests')
    else:
        form = ProjectRequestForm()

    return render(
        request,
        'projects/request_project.html',
        {'form': form}
    )


@employee_company_required
def my_project_requests(request):
    project_requests = ProjectRequest.objects.filter(
        company=request.user.company,
        requested_by=request.user
    ).select_related(
        'department',
        'assigned_reviewer'
    )

    return render(
        request,
        'projects/my_requests.html',
        {'project_requests': project_requests}
    )


@customer_required
def customer_projects(request):
    customer_company_ids = list(
        CustomerRelationship.objects.filter(
            customer=request.user
        ).values_list('company_id', flat=True)
    )

    if request.user.company_id and request.user.company_id not in customer_company_ids:
        customer_company_ids.append(request.user.company_id)

    projects = Project.objects.filter(
        customer=request.user,
        company_id__in=customer_company_ids
    ).select_related(
        'company',
        'department',
        'project_manager'
    )

    return render(
        request,
        'projects/customer_projects.html',
        {'projects': projects}
    )


@login_required
def owner_projects_hub(request):
    if request.user.role != 'BUSINESS_OWNER':
        return redirect('dashboard-redirect')

    User = get_user_model()
    company = request.user.company

    project_requests = ProjectRequest.objects.filter(
        company=company
    ).select_related('requested_by', 'department').order_by('-created_at')

    projects = Project.objects.filter(
        company=company
    ).select_related('customer', 'department', 'project_manager').order_by('-created_at')

    departments = Department.objects.filter(
        company=company,
        is_active=True
    ).order_by('name')

    managers = User.objects.filter(
        company=company,
        role='MANAGER',
        is_active=True
    ).order_by('first_name', 'username')

    return render(request, 'projects/owner_projects_hub.html', {
        'project_requests': project_requests,
        'projects': projects,
        'departments': departments,
        'managers': managers,
        'pending_requests_count': project_requests.filter(status__in=['PENDING', 'UNDER_REVIEW', 'MORE_INFO']).count(),
        'active_projects_count': projects.filter(status__in=['NOT_STARTED', 'IN_PROGRESS']).count(),
        'completed_projects_count': projects.filter(status='COMPLETED').count(),
        'total_projects_count': projects.count(),
        'status_choices': Project.STATUS_CHOICES,
        'priority_choices': ProjectRequest.PRIORITY_CHOICES,
    })


@login_required
def review_project_request(request, request_id):
    if request.user.role != 'BUSINESS_OWNER':
        return redirect('dashboard-redirect')

    User = get_user_model()
    company = request.user.company

    project_request = get_object_or_404(
        ProjectRequest.objects.select_related('requested_by', 'department', 'assigned_reviewer'),
        id=request_id,
        company=company
    )

    departments = Department.objects.filter(company=company, is_active=True).order_by('name')
    managers = User.objects.filter(company=company, role='MANAGER', is_active=True).order_by('first_name', 'username')

    if request.method == 'POST':
        action = request.POST.get('action')
        review_note = request.POST.get('review_note', '').strip()

        if action == 'convert':
            if Project.objects.filter(project_request=project_request).exists():
                messages.error(request, 'This request has already been converted into an official project.')
                return redirect('projects:owner-projects-hub')

            department_id = request.POST.get('department')
            manager_id = request.POST.get('project_manager')
            start_date = request.POST.get('start_date') or project_request.estimated_start_date
            deadline = request.POST.get('deadline') or project_request.expected_completion_date

            department = Department.objects.filter(id=department_id, company=company).first() if department_id else project_request.department
            manager = User.objects.filter(id=manager_id, company=company, role='MANAGER').first() if manager_id else None

            with transaction.atomic():
                Project.objects.create(
                    company=company,
                    customer=project_request.requested_by if project_request.requested_by.role == 'CUSTOMER' else None,
                    project_request=project_request,
                    department=department,
                    title=project_request.title,
                    description=project_request.description,
                    project_manager=manager,
                    created_by=request.user,
                    status='NOT_STARTED',
                    priority=project_request.priority,
                    start_date=start_date or None,
                    deadline=deadline or None,
                )

                project_request.status = 'CONVERTED'
                project_request.assigned_reviewer = request.user
                project_request.review_note = review_note
                project_request.reviewed_at = timezone.now()
                project_request.save()

                ProjectRequestActivity.objects.create(
                    project_request=project_request,
                    performed_by=request.user,
                    action='Converted to Official Project',
                    description=review_note or 'Approved by Business Owner and converted to an official company project.'
                )

            messages.success(request, f'"{project_request.title}" is now an official company project.')
            return redirect('projects:owner-projects-hub')

        elif action in ['UNDER_REVIEW', 'MORE_INFO', 'REJECTED']:
            project_request.status = action
            project_request.assigned_reviewer = request.user
            project_request.review_note = review_note
            project_request.reviewed_at = timezone.now()
            project_request.save()

            ProjectRequestActivity.objects.create(
                project_request=project_request,
                performed_by=request.user,
                action=f'Status Updated to {project_request.get_status_display()}',
                description=review_note or f'Status changed to {project_request.get_status_display()}.'
            )

            messages.success(request, f'Request status updated to {project_request.get_status_display()}.')
            return redirect('projects:review-project-request', request_id=project_request.id)

    return render(request, 'projects/review_project_request.html', {
        'project_request': project_request,
        'attachments': project_request.attachments.all(),
        'activities': project_request.activities.select_related('performed_by').all(),
        'departments': departments,
        'managers': managers,
    })


@login_required
@require_POST
def update_project_status(request, project_id):
    if request.user.role != 'BUSINESS_OWNER':
        return redirect('dashboard-redirect')

    project = get_object_or_404(Project, id=project_id, company=request.user.company)
    new_status = request.POST.get('status')
    valid_statuses = [choice[0] for choice in Project.STATUS_CHOICES]

    if new_status in valid_statuses:
        project.status = new_status
        project.save(update_fields=['status', 'updated_at'])
        messages.success(request, f'"{project.title}" status updated to {project.get_status_display()}.')

    return redirect('projects:owner-projects-hub')


@login_required
@require_POST
def create_official_project(request):
    if request.user.role != 'BUSINESS_OWNER':
        return redirect('dashboard-redirect')

    User = get_user_model()
    company = request.user.company

    title = request.POST.get('title', '').strip()
    description = request.POST.get('description', '').strip()
    department_id = request.POST.get('department')
    manager_id = request.POST.get('project_manager')
    priority = request.POST.get('priority', 'MEDIUM')
    start_date = request.POST.get('start_date') or None
    deadline = request.POST.get('deadline') or None

    if not title or not description:
        messages.error(request, 'Project title and description are required.')
        return redirect('projects:owner-projects-hub')

    department = Department.objects.filter(id=department_id, company=company).first() if department_id else None
    manager = User.objects.filter(id=manager_id, company=company, role='MANAGER').first() if manager_id else None

    Project.objects.create(
        company=company,
        department=department,
        title=title,
        description=description,
        project_manager=manager,
        created_by=request.user,
        priority=priority,
        start_date=start_date,
        deadline=deadline,
    )

    messages.success(request, f'Project "{title}" created successfully.')
    return redirect('projects:owner-projects-hub')


@login_required
def owner_tasks_board(request):
    if request.user.role != 'BUSINESS_OWNER':
        return redirect('dashboard-redirect')

    User = get_user_model()
    company = request.user.company

    tasks = Task.objects.filter(
        company=company
    ).select_related('project', 'department', 'assigned_to').order_by('-created_at')

    selected_project = request.GET.get('project')
    selected_status = request.GET.get('status')

    if selected_project:
        tasks = tasks.filter(project_id=selected_project)
    if selected_status:
        tasks = tasks.filter(status=selected_status)

    projects = Project.objects.filter(company=company).order_by('title')
    departments = Department.objects.filter(company=company, is_active=True).order_by('name')
    staff = User.objects.filter(
        company=company,
        role__in=['MANAGER', 'EMPLOYEE'],
        is_active=True
    ).order_by('first_name', 'username')

    all_company_tasks = Task.objects.filter(company=company)

    return render(request, 'projects/owner_tasks_board.html', {
        'tasks': tasks,
        'projects': projects,
        'departments': departments,
        'staff': staff,
        'selected_project': selected_project,
        'selected_status': selected_status,
        'status_choices': Task.STATUS_CHOICES,
        'priority_choices': ProjectRequest.PRIORITY_CHOICES,
        'todo_count': all_company_tasks.filter(status='TODO').count(),
        'in_progress_count': all_company_tasks.filter(status='IN_PROGRESS').count(),
        'in_review_count': all_company_tasks.filter(status='IN_REVIEW').count(),
        'completed_count': all_company_tasks.filter(status='COMPLETED').count(),
    })


@login_required
@require_POST
def create_task(request):
    if request.user.role != 'BUSINESS_OWNER':
        return redirect('dashboard-redirect')

    User = get_user_model()
    company = request.user.company

    title = request.POST.get('title', '').strip()
    description = request.POST.get('description', '').strip()
    project_id = request.POST.get('project')
    department_id = request.POST.get('department')
    assigned_to_id = request.POST.get('assigned_to')
    priority = request.POST.get('priority', 'MEDIUM')
    due_date = request.POST.get('due_date') or None

    if not title or not project_id:
        messages.error(request, 'Task title and project are required.')
        return redirect('projects:owner-tasks-board')

    project = get_object_or_404(Project, id=project_id, company=company)
    department = Department.objects.filter(id=department_id, company=company).first() if department_id else project.department
    assignee = User.objects.filter(id=assigned_to_id, company=company, role__in=['MANAGER', 'EMPLOYEE']).first() if assigned_to_id else None

    Task.objects.create(
        company=company,
        project=project,
        department=department,
        title=title,
        description=description,
        assigned_to=assignee,
        created_by=request.user,
        priority=priority,
        due_date=due_date,
    )

    messages.success(request, f'Task "{title}" created.')
    return redirect('projects:owner-tasks-board')


@login_required
@require_POST
def update_task_status(request, task_id):
    if request.user.role != 'BUSINESS_OWNER':
        return redirect('dashboard-redirect')

    task = get_object_or_404(Task, id=task_id, company=request.user.company)
    new_status = request.POST.get('status')
    valid_statuses = [choice[0] for choice in Task.STATUS_CHOICES]

    if new_status in valid_statuses:
        task.status = new_status
        task.save(update_fields=['status', 'updated_at'])
        messages.success(request, f'Task "{task.title}" moved to {task.get_status_display()}.')

    return redirect(request.META.get('HTTP_REFERER') or 'projects:owner-tasks-board')


@login_required
@require_POST
def delete_task(request, task_id):
    if request.user.role != 'BUSINESS_OWNER':
        return redirect('dashboard-redirect')

    task = get_object_or_404(Task, id=task_id, company=request.user.company)
    title = task.title
    task.delete()
    messages.success(request, f'Task "{title}" deleted.')
    return redirect('projects:owner-tasks-board')


@login_required
@require_POST
def manager_review_request(request, request_id):
    if request.user.role != 'MANAGER':
        return redirect('dashboard-redirect')

    dept = _get_manager_dept(request.user)
    req_qs = ProjectRequest.objects.filter(company=request.user.company)
    if dept:
        req_qs = req_qs.filter(Q(department=dept) | Q(department__isnull=True))

    project_request = get_object_or_404(req_qs, id=request_id)

    new_status = request.POST.get('status')
    note = request.POST.get('review_note', '').strip()
    valid_statuses = ['UNDER_REVIEW', 'MORE_INFO', 'APPROVED', 'REJECTED']

    if new_status in valid_statuses:
        project_request.status = new_status
        project_request.assigned_reviewer = request.user
        project_request.reviewed_at = timezone.now()
        if note:
            project_request.review_note = note
        if dept and not project_request.department:
            project_request.department = dept
        project_request.save()

        ProjectRequestActivity.objects.create(
            project_request=project_request,
            performed_by=request.user,
            action=f'Status set to {project_request.get_status_display()}',
            description=note or f'Updated by {request.user.get_full_name() or request.user.username}.'
        )
        messages.success(request, f'Request "{project_request.title}" updated to {project_request.get_status_display()}.')

    return redirect('manager-dashboard')


@login_required
@require_POST
def manager_convert_request(request, request_id):
    if request.user.role != 'MANAGER':
        return redirect('dashboard-redirect')

    company = request.user.company
    if not company:
        messages.error(request, 'No company is associated with your account.')
        return redirect('manager-dashboard')

    dept = _get_manager_dept(request.user)
    req_qs = ProjectRequest.objects.filter(company=company)
    if dept:
        req_qs = req_qs.filter(Q(department=dept) | Q(department__isnull=True))

    project_request = get_object_or_404(req_qs, id=request_id)

    if project_request.status != 'APPROVED':
        messages.error(request, 'Only approved requests can be converted into projects.')
        return redirect('manager-dashboard')

    if Project.objects.filter(project_request=project_request).exists():
        messages.info(request, f'"{project_request.title}" is already converted into an official project.')
        return redirect('manager-dashboard')

    target_dept = project_request.department or dept
    note = request.POST.get('review_note', '').strip()

    with transaction.atomic():
        Project.objects.create(
            company=company,
            customer=project_request.requested_by if project_request.requested_by.role == 'CUSTOMER' else None,
            project_request=project_request,
            department=target_dept,
            title=project_request.title,
            description=project_request.description,
            project_manager=request.user,
            created_by=request.user,
            status='NOT_STARTED',
            priority=project_request.priority,
            start_date=project_request.estimated_start_date,
            deadline=project_request.expected_completion_date,
        )

        project_request.status = 'CONVERTED'
        project_request.assigned_reviewer = request.user
        project_request.reviewed_at = timezone.now()
        if target_dept and not project_request.department:
            project_request.department = target_dept
        if note:
            project_request.review_note = note
        project_request.save()

        ProjectRequestActivity.objects.create(
            project_request=project_request,
            performed_by=request.user,
            action='Converted to Official Project',
            description=note or f'Approved and converted to project by {request.user.get_full_name() or request.user.username}.'
        )

    messages.success(request, f'"{project_request.title}" converted into a department project.')
    return redirect('manager-dashboard')


@login_required
@require_POST
def manager_update_project_status(request, project_id):
    if request.user.role != 'MANAGER':
        return redirect('dashboard-redirect')

    dept = _get_manager_dept(request.user)
    projects_qs = Project.objects.filter(company=request.user.company)
    if dept:
        projects_qs = projects_qs.filter(Q(department=dept) | Q(project_manager=request.user)).distinct()

    project = get_object_or_404(projects_qs, id=project_id)
    new_status = request.POST.get('status')
    valid_statuses = [choice[0] for choice in Project.STATUS_CHOICES]

    if new_status in valid_statuses:
        project.status = new_status
        project.save(update_fields=['status', 'updated_at'])
        messages.success(request, f'Project "{project.title}" marked as {project.get_status_display()}.')

    return redirect('manager-dashboard')


@login_required
@require_POST
def manager_create_task(request):
    if request.user.role != 'MANAGER':
        return redirect('dashboard-redirect')

    dept = _get_manager_dept(request.user)
    title = request.POST.get('title', '').strip()
    description = request.POST.get('description', '').strip()
    project_id = request.POST.get('project')
    assigned_to_id = request.POST.get('assigned_to')
    priority = request.POST.get('priority', 'MEDIUM')
    due_date = request.POST.get('due_date') or None

    if not title or not project_id:
        messages.error(request, 'Task title and project are required.')
        return redirect('projects:manager-tasks')

    projects_qs = Project.objects.filter(company=request.user.company)
    if dept:
        projects_qs = projects_qs.filter(Q(department=dept) | Q(project_manager=request.user)).distinct()

    project = get_object_or_404(projects_qs, id=project_id)
    User = get_user_model()
    assignee = None
    if assigned_to_id:
        assignee_qs = User.objects.filter(
            id=assigned_to_id,
            company=request.user.company,
            role__in=['MANAGER', 'EMPLOYEE'],
            is_active=True
        )
        if dept:
            assignee_qs = assignee_qs.filter(department=dept)
        assignee = assignee_qs.first()

    Task.objects.create(
        company=request.user.company,
        project=project,
        department=dept or project.department,
        title=title,
        description=description,
        assigned_to=assignee,
        created_by=request.user,
        status='TODO',
        priority=priority if priority in dict(ProjectRequest.PRIORITY_CHOICES) else 'MEDIUM',
        due_date=due_date,
    )
    messages.success(request, f'Task "{title}" created.')
    return redirect('projects:manager-tasks')


@login_required
@require_POST
def manager_update_task_status(request, task_id):
    if request.user.role != 'MANAGER':
        return redirect('dashboard-redirect')

    dept = _get_manager_dept(request.user)
    tasks_qs = Task.objects.filter(company=request.user.company)
    if dept:
        tasks_qs = tasks_qs.filter(
            Q(department=dept) | Q(project__department=dept) | Q(project__project_manager=request.user)
        ).distinct()

    task = get_object_or_404(tasks_qs, id=task_id)
    new_status = request.POST.get('status')
    valid_statuses = [choice[0] for choice in Task.STATUS_CHOICES]

    if new_status in valid_statuses:
        task.status = new_status
        task.save(update_fields=['status', 'updated_at'])
        messages.success(request, f'Task "{task.title}" moved to {task.get_status_display()}.')

    return redirect('manager-dashboard')


@login_required
@require_POST
def manager_create_project(request):
    if request.user.role != 'MANAGER':
        return redirect('dashboard-redirect')

    company = request.user.company
    if not company:
        messages.error(request, 'No company is associated with your account.')
        return redirect('manager-dashboard')

    dept = _get_manager_dept(request.user)
    title = request.POST.get('title', '').strip()
    description = request.POST.get('description', '').strip()
    priority = request.POST.get('priority', 'MEDIUM')
    status = request.POST.get('status', 'NOT_STARTED')
    start_date = request.POST.get('start_date') or None
    deadline = request.POST.get('deadline') or None

    if not title:
        messages.error(request, 'Project title is required.')
        return redirect('projects:manager-projects')

    valid_priorities = dict(ProjectRequest.PRIORITY_CHOICES)
    valid_statuses = dict(Project.STATUS_CHOICES)

    Project.objects.create(
        company=company,
        department=dept,
        title=title,
        description=description or f'Department roadmap/project for {dept.name if dept else company.name}.',
        project_manager=request.user,
        created_by=request.user,
        status=status if status in valid_statuses else 'NOT_STARTED',
        priority=priority if priority in valid_priorities else 'MEDIUM',
        start_date=start_date,
        deadline=deadline,
    )

    messages.success(request, f'Project "{title}" created for your department.')
    return redirect('projects:manager-projects')

@login_required
def manager_projects(request):
    if request.user.role != 'MANAGER':
        return redirect('dashboard-redirect')

    company = request.user.company
    dept = _get_manager_dept(request.user)

    if not company:
        messages.error(request, 'No company is associated with your account.')
        return redirect('manager-dashboard')

    projects = Project.objects.filter(company=company)

    if dept:
        projects = projects.filter(
            Q(department=dept) | Q(project_manager=request.user)
        ).distinct()
    else:
        projects = projects.filter(project_manager=request.user)

    today = timezone.now().date()

    context = {
        'department': dept,
        'projects': projects,
        'total_projects': projects.count(),
        'active_projects': projects.filter(
            status='IN_PROGRESS'
        ).count(),
        'completed_projects': projects.filter(
            status='COMPLETED'
        ).count(),
        'overdue_projects': projects.filter(
            deadline__lt=today
        ).exclude(
            status__in=['COMPLETED', 'CANCELLED']
        ).count(),
    }

    return render(
        request,
        'projects/manager_projects.html',
        context
    )

@login_required
def manager_tasks(request):
    if request.user.role != 'MANAGER':
        return redirect('dashboard-redirect')

    company = request.user.company
    dept = _get_manager_dept(request.user)

    if not company:
        messages.error(request, 'No company is associated with your account.')
        return redirect('manager-dashboard')

    User = get_user_model()

    # Department projects
    projects = Project.objects.filter(company=company)

    if dept:
        projects = projects.filter(
            Q(department=dept) | Q(project_manager=request.user)
        ).distinct()
    else:
        projects = projects.filter(project_manager=request.user)

    # Department tasks
    tasks = Task.objects.filter(company=company)

    if dept:
        tasks = tasks.filter(
            Q(department=dept) |
            Q(project__department=dept) |
            Q(project__project_manager=request.user)
        ).distinct()
    else:
        tasks = tasks.filter(
            Q(created_by=request.user) |
            Q(project__project_manager=request.user)
        ).distinct()

    # Filters
    selected_status = request.GET.get('status', '')
    selected_project = request.GET.get('project', '')

    valid_statuses = dict(Task.STATUS_CHOICES)

    if selected_status in valid_statuses:
        tasks = tasks.filter(status=selected_status)

    if selected_project.isdigit():
        tasks = tasks.filter(project_id=selected_project)

    all_tasks = Task.objects.filter(company=company)

    if dept:
        all_tasks = all_tasks.filter(
            Q(department=dept) |
            Q(project__department=dept) |
            Q(project__project_manager=request.user)
        ).distinct()
    else:
        all_tasks = all_tasks.filter(
            Q(created_by=request.user) |
            Q(project__project_manager=request.user)
        ).distinct()

    employees = User.objects.filter(
        company=company,
        department=dept,
        role='EMPLOYEE',
        is_active=True
    ).order_by('first_name', 'username')

    context = {
        'department': dept,
        'tasks': tasks.select_related(
            'project', 'assigned_to', 'created_by'
        ).order_by('due_date', '-created_at'),

        'projects': projects.order_by('title'),
        'employees': employees,

        'selected_status': selected_status,
        'selected_project': selected_project,

        'status_choices': Task.STATUS_CHOICES,
        'priority_choices': ProjectRequest.PRIORITY_CHOICES,

        'total_tasks': all_tasks.count(),
        'todo_count': all_tasks.filter(status='TODO').count(),
        'in_progress_count': all_tasks.filter(status='IN_PROGRESS').count(),
        'in_review_count': all_tasks.filter(status='IN_REVIEW').count(),
        'completed_count': all_tasks.filter(status='COMPLETED').count(),
    }

    return render(
        request,
        'projects/manager_tasks.html',
        context
    )
@login_required
def manager_deadlines(request):
    if request.user.role != 'MANAGER':
        return redirect('dashboard-redirect')

    company = request.user.company
    dept = _get_manager_dept(request.user)

    if not company:
        messages.error(request, 'No company is associated with your account.')
        return redirect('manager-dashboard')

    today = timezone.now().date()

    projects = Project.objects.filter(
        company=company,
        deadline__isnull=False
    )

    tasks = Task.objects.filter(
        company=company,
        due_date__isnull=False
    )

    if dept:
        projects = projects.filter(
            Q(department=dept) |
            Q(project_manager=request.user)
        ).distinct()

        tasks = tasks.filter(
            Q(department=dept) |
            Q(project__department=dept) |
            Q(created_by=request.user) |
            Q(project__project_manager=request.user)
        ).distinct()
    else:
        projects = projects.filter(
            project_manager=request.user
        )

        tasks = tasks.filter(
            Q(created_by=request.user) |
            Q(project__project_manager=request.user)
        ).distinct()

    deadline_items = []

    for project in projects.select_related(
        'project_manager', 'department'
    ):
        deadline_items.append({
            'title': project.title,
            'type': 'Project',
            'related_project': None,
            'assigned_person': project.project_manager,
            'due_date': project.deadline,
            'status': project.status,
            'priority': project.priority,
        })

    for task in tasks.select_related(
        'project', 'assigned_to', 'department'
    ):
        deadline_items.append({
            'title': task.title,
            'type': 'Task',
            'related_project': task.project,
            'assigned_person': task.assigned_to,
            'due_date': task.due_date,
            'status': task.status,
            'priority': task.priority,
        })

    deadline_items.sort(key=lambda item: item['due_date'])

    total_deadlines = len(deadline_items)

    completed_count = sum(
        1 for item in deadline_items
        if item['status'] == 'COMPLETED'
    )

    overdue_count = sum(
        1 for item in deadline_items
        if item['due_date'] < today
        and item['status'] not in ['COMPLETED', 'CANCELLED']
    )

    upcoming_count = sum(
        1 for item in deadline_items
        if item['due_date'] >= today
        and item['status'] not in ['COMPLETED', 'CANCELLED']
    )

    context = {
        'department': dept,
        'deadlines': deadline_items,
        'total_deadlines': total_deadlines,
        'upcoming_count': upcoming_count,
        'overdue_count': overdue_count,
        'completed_count': completed_count,
        'today': today,
    }

    return render(
        request,
        'projects/manager_deadlines.html',
        context
    )

@login_required
def manager_reports(request):

    if request.user.role != 'MANAGER':
        return redirect('dashboard-redirect')

    company = request.user.company
    dept = _get_manager_dept(request.user)

    if not company:
        messages.error(request, 'No company is associated with your account.')
        return redirect('manager-dashboard')

    today = timezone.now().date()

    # Department projects
    projects = Project.objects.filter(company=company)

    if dept:
        projects = projects.filter(
            Q(department=dept) |
            Q(project_manager=request.user)
        ).distinct()
    else:
        projects = projects.filter(
            project_manager=request.user
        )

    # Department tasks
    tasks = Task.objects.filter(company=company)

    if dept:
        tasks = tasks.filter(
            Q(department=dept) |
            Q(project__department=dept) |
            Q(project__project_manager=request.user)
        ).distinct()
    else:
        tasks = tasks.filter(
            Q(created_by=request.user) |
            Q(project__project_manager=request.user)
        ).distinct()

    # PROJECT ANALYTICS
    project_status = {
        'not_started': projects.filter(status='NOT_STARTED').count(),
        'in_progress': projects.filter(status='IN_PROGRESS').count(),
        'on_hold': projects.filter(status='ON_HOLD').count(),
        'completed': projects.filter(status='COMPLETED').count(),
        'cancelled': projects.filter(status='CANCELLED').count(),
    }

    # TASK ANALYTICS
    task_status = {
        'todo': tasks.filter(status='TODO').count(),
        'in_progress': tasks.filter(status='IN_PROGRESS').count(),
        'in_review': tasks.filter(status='IN_REVIEW').count(),
        'completed': tasks.filter(status='COMPLETED').count(),
    }

    # DEADLINE ANALYTICS
    overdue_projects = projects.filter(
        deadline__lt=today
    ).exclude(
        status__in=['COMPLETED', 'CANCELLED']
    ).count()

    overdue_tasks = tasks.filter(
        due_date__lt=today
    ).exclude(
        status='COMPLETED'
    ).count()

    upcoming_projects = projects.filter(
        deadline__gte=today
    ).exclude(
        status__in=['COMPLETED', 'CANCELLED']
    ).count()

    upcoming_tasks = tasks.filter(
        due_date__gte=today
    ).exclude(
        status='COMPLETED'
    ).count()

    # EMPLOYEE WORKLOAD
    employee_workload = tasks.filter(
        assigned_to__isnull=False
    ).values(
        'assigned_to_id',
        'assigned_to__first_name',
        'assigned_to__username'
    ).annotate(
        total_tasks=Count('id'),
        completed_tasks=Count(
            'id',
            filter=Q(status='COMPLETED')
        )
    ).order_by('-total_tasks')

    employee_reports = []

    for employee in employee_workload:
        name = (
            employee['assigned_to__first_name']
            or employee['assigned_to__username']
        )

        total = employee['total_tasks']
        completed = employee['completed_tasks']

        employee_reports.append({
            'name': name,
            'total_tasks': total,
            'completed_tasks': completed,
            'pending_tasks': total - completed,
            'completion_rate': round(
                (completed / total) * 100
            ) if total else 0,
        })

    # MONTHLY TASK CREATION TREND
    monthly_activity = tasks.annotate(
        month=TruncMonth('created_at')
    ).values(
        'month'
    ).annotate(
        total=Count('id')
    ).order_by('month')

    monthly_reports = [
        {
            'month': item['month'].strftime('%b %Y'),
            'total': item['total'],
        }
        for item in monthly_activity
    ]

    total_projects = projects.count()
    total_tasks = tasks.count()

    completed_tasks = task_status['completed']

    context = {
        'department': dept,

        'total_projects': total_projects,
        'total_tasks': total_tasks,

        'completed_projects': project_status['completed'],
        'completed_tasks': completed_tasks,

        'project_status': project_status,
        'task_status': task_status,

        'overdue_projects': overdue_projects,
        'overdue_tasks': overdue_tasks,

        'upcoming_projects': upcoming_projects,
        'upcoming_tasks': upcoming_tasks,

        'task_completion_rate': round(
            (completed_tasks / total_tasks) * 100
        ) if total_tasks else 0,

        'employee_reports': employee_reports,
        'monthly_reports': monthly_reports,
    }

    return render(
        request,
        'projects/manager_reports.html',
        context
    )