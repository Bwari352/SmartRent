from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import path

from accounts.views import (
    PostOnlyLogoutView,
    SmartRentAuthenticationForm,
    administrator_dashboard,
    home,
    landlord_dashboard,
    landlord_register,
    register,
    student_profile,
    student_dashboard,
)
from django.contrib.auth.views import LoginView
from rooms.views import (
    landlord_property_detail,
    landlord_property_edit,
    landlord_property_list,
    landlord_record_move_in,
    landlord_record_move_out,
    landlord_room_list,
    property_register,
    room_deactivate,
    room_edit,
    room_reactivate,
    room_register,
    student_accommodation_detail,
    student_accommodation_list,
    student_room_request_cancel,
    student_room_request_create,
    student_room_request_list,
    landlord_room_request_decide,
    landlord_room_request_list,
    notification_list,
    notification_mark_read,
)

urlpatterns = [
    path('admin/', admin.site.urls),
    path('accounts/register/', register, name='register'),
    path('accounts/landlord/register/', landlord_register, name='landlord_register'),
    path(
        'accounts/administrator/dashboard/',
        administrator_dashboard,
        name='administrator_dashboard',
    ),
    path(
        'accounts/landlord/dashboard/',
        landlord_dashboard,
        name='landlord_dashboard',
    ),
    path(
        'properties/register/',
        property_register,
        name='property_register',
    ),
    path(
        'properties/',
        landlord_property_list,
        name='landlord_property_list',
    ),
    path(
        'properties/<int:property_id>/',
        landlord_property_detail,
        name='landlord_property_detail',
    ),
    path(
        'allocations/<int:allocation_id>/move-in/',
        landlord_record_move_in,
        name='landlord_record_move_in',
    ),
    path(
    'allocations/<int:allocation_id>/move-out/',
    landlord_record_move_out,
    name='landlord_record_move_out',
    ),
    path(
        'properties/<int:property_id>/edit/',
        landlord_property_edit,
        name='landlord_property_edit',
    ),
    path(
        'rooms/register/',
        room_register,
        name='room_register',
    ),
    path(
        'rooms/',
        landlord_room_list,
        name='landlord_room_list',
    ),
    path(
        'rooms/<int:room_id>/edit/',
        room_edit,
        name='room_edit',
    ),
    path(
        'rooms/<int:room_id>/deactivate/',
        room_deactivate,
        name='room_deactivate',
    ),
    path(
        'rooms/<int:room_id>/reactivate/',
        room_reactivate,
        name='room_reactivate',
    ),
    path(
        'accounts/student/dashboard/',
        student_dashboard,
        name='student_dashboard',
    ),
    path(
        'accounts/student/accommodation/',
        student_accommodation_list,
        name='student_accommodation_list',
    ),
    path(
        'accounts/student/accommodation/<int:property_id>/',
        student_accommodation_detail,
        name='student_accommodation_detail',
    ),
    path(
        'accounts/student/room-requests/',
        student_room_request_list,
        name='student_room_request_list',
    ),
    path(
        'accounts/student/room-requests/<int:request_id>/cancel/',
        student_room_request_cancel,
        name='student_room_request_cancel',
    ),
    path(
        'accounts/student/rooms/<int:room_id>/request/',
        student_room_request_create,
        name='student_room_request_create',
    ),
    path(
        'accounts/landlord/room-requests/',
        landlord_room_request_list,
        name='landlord_room_request_list',
    ),
    path(
        'accounts/landlord/room-requests/<int:request_id>/decide/',
        landlord_room_request_decide,
        name='landlord_room_request_decide',
    ),
    path(
        'accounts/notifications/',
        notification_list,
        name='notification_list',
    ),
    path(
        'accounts/notifications/<int:notification_id>/read/',
        notification_mark_read,
        name='notification_mark_read',
    ),
    path(
        'accounts/student/profile/',
        student_profile,
        name='student_profile',
    ),
    path(
        'accounts/login/',
        LoginView.as_view(
            template_name='accounts/login.html',
            authentication_form=SmartRentAuthenticationForm,
        ),
        name='login',
    ),
    path('accounts/logout/', PostOnlyLogoutView.as_view(), name='logout'),
    path('', home, name='home'),
]
if settings.DEBUG:
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT,
    )
    
