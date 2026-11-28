from django.urls import path
from . import views

app_name = 'projects'

urlpatterns = [
    path('request/', views.request_project, name='request-project'),
    path('my-requests/', views.my_project_requests, name='my-project-requests'),
    path('my-projects/', views.customer_projects, name='customer-projects'),
    path('owner/hub/', views.owner_projects_hub, name='owner-projects-hub'),
    path('owner/request/<int:request_id>/review/', views.review_project_request, name='review-project-request'),
    path('owner/project/<int:project_id>/status/', views.update_project_status, name='update-project-status'),
    path('owner/project/create/', views.create_official_project, name='create-official-project'),

    path('owner/tasks/', views.owner_tasks_board, name='owner-tasks-board'),
    path('owner/tasks/create/', views.create_task, name='create-task'),
    path('owner/tasks/<int:task_id>/status/', views.update_task_status, name='update-task-status'),
    path('owner/tasks/<int:task_id>/delete/', views.delete_task, name='delete-task'),
]