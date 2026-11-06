from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Count, Prefetch, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import ApprovalStatus, User

from .forms import (
    MoveInForm,
    MoveOutForm,
    PropertyRegistrationForm,
    PropertyUpdateForm,
    RoomRegistrationForm,
    RoomUpdateForm,
)
from .models import (
    Allocation,
    Notification,
    Property,
    PropertyImage,
    Room,
    RoomRequest,
)
from .notifications import create_notification


def _sync_room_status(room):
    if room.status == Room.Status.MAINTENANCE:
        return

    active_allocation_count = Allocation.objects.filter(
        room=room,
        active_student__isnull=False,
    ).count()
    expected_status = (
        Room.Status.OCCUPIED
        if active_allocation_count >= room.capacity
        else Room.Status.AVAILABLE
    )
    if room.status != expected_status:
        room.status = expected_status
        room.save(update_fields=("status",))


@login_required
def property_register(request):
    if (
        request.user.role != User.Role.LANDLORD
        or request.user.approval_status != ApprovalStatus.APPROVED
    ):
        raise PermissionDenied(
            "Only approved landlord accounts can register properties."
        )

    if request.method == "POST":
        additional_images = request.FILES.getlist("additional_images")
        form = PropertyRegistrationForm(
            request.POST,
            request.FILES,
            landlord=request.user,
        )
        if form.is_valid():
            try:
                with transaction.atomic():
                    property_instance = form.save(commit=False)
                    property_instance.landlord = request.user
                    property_instance.approval_status = (
                        Property.ApprovalStatus.PENDING
                    )
                    property_instance.full_clean(validate_constraints=False)
                    property_instance.save()
                    for image in additional_images:
                        PropertyImage.objects.create(
                            property=property_instance,
                            image=image,
                        )
            except IntegrityError:
                form.add_error(
                    None,
                    "You have already registered a property with this name "
                    "and location.",
                )
            else:
                messages.success(
                    request,
                    "Property registered successfully and submitted for approval.",
                )
                return redirect("landlord_dashboard")
    else:
        form = PropertyRegistrationForm(landlord=request.user)

    return render(request, "rooms/property_form.html", {"form": form})


@login_required
def room_register(request):
    if (
        request.user.role != User.Role.LANDLORD
        or request.user.approval_status != ApprovalStatus.APPROVED
    ):
        raise PermissionDenied(
            "Only approved landlord accounts can register rooms."
        )

    if request.method == "POST":
        form = RoomRegistrationForm(
            request.POST,
            request.FILES,
            user=request.user,
        )
        if form.is_valid():
            try:
                with transaction.atomic():
                    room = form.save(commit=False)
                    room.status = Room.Status.AVAILABLE
                    room.save()
            except IntegrityError:
                form.add_error(
                    "room_number",
                    "A room with this number already exists in this property.",
                )
                messages.error(
                    request,
                    "The room could not be added because that number is "
                    "already in use for the selected property.",
                )
            else:
                messages.success(request, "Room added successfully.")
                return redirect("landlord_dashboard")
    else:
        form = RoomRegistrationForm(user=request.user)

    return render(request, "rooms/room_form.html", {"form": form})


@login_required
def landlord_room_list(request):
    if (
        request.user.role != User.Role.LANDLORD
        or request.user.approval_status != ApprovalStatus.APPROVED
    ):
        raise PermissionDenied(
            "Only approved landlord accounts can view their rooms."
        )

    rooms = (
        Room.objects.filter(property__landlord=request.user)
        .select_related("property")
    )
    return render(request, "rooms/room_list.html", {"rooms": rooms})


@login_required
def landlord_property_list(request):
    if (
        request.user.role != User.Role.LANDLORD
        or request.user.approval_status != ApprovalStatus.APPROVED
    ):
        raise PermissionDenied(
            "Only approved landlord accounts can view their properties."
        )

    properties = (
        Property.objects.filter(landlord=request.user)
        .annotate(
            registered_room_count=Count("rooms", distinct=True),
            available_room_count=Count(
                "rooms",
                filter=Q(
                    rooms__is_active=True,
                    rooms__status=Room.Status.AVAILABLE,
                ),
                distinct=True,
            ),
            occupied_room_count=Count(
                "rooms",
                filter=Q(
                    rooms__is_active=True,
                    rooms__status=Room.Status.OCCUPIED,
                ),
                distinct=True,
            ),
            maintenance_room_count=Count(
                "rooms",
                filter=Q(
                    rooms__is_active=True,
                    rooms__status=Room.Status.MAINTENANCE,
                ),
                distinct=True,
            ),
        )
    )
    return render(
        request,
        "rooms/property_list.html",
        {"properties": properties},
    )


@login_required
def landlord_property_detail(request, property_id):
    if (
        request.user.role != User.Role.LANDLORD
        or request.user.approval_status != ApprovalStatus.APPROVED
    ):
        raise PermissionDenied(
            "Only approved landlord accounts can view property details."
        )

    property_instance = get_object_or_404(
        Property.objects.filter(landlord=request.user).prefetch_related(
            "images",
            Prefetch(
                "rooms",
                queryset=Room.objects.prefetch_related(
                    Prefetch(
                        "allocations",
                        queryset=Allocation.objects.filter(
                            active_student__isnull=False,
                        ).select_related("student", "active_student"),
                        to_attr="active_allocations",
                    )
                ),
            ),
        ),
        pk=property_id,
    )
    return render(
        request,
        "rooms/property_detail.html",
        {
            "property": property_instance,
            "today": timezone.localdate(),
        },
    )


@login_required
@require_POST
def landlord_record_move_in(request, allocation_id):
    if (
        request.user.role != User.Role.LANDLORD
        or request.user.approval_status != ApprovalStatus.APPROVED
    ):
        raise PermissionDenied(
            "Only approved landlords can record student move-ins."
        )

    with transaction.atomic():
        allocation = get_object_or_404(
            Allocation.objects.select_for_update().filter(
                room__property__landlord=request.user,
                active_student__isnull=False,
            ),
            pk=allocation_id,
        )
        if allocation.move_in_date is not None:
            messages.error(request, "A move-in date has already been recorded.")
            return redirect(
                "landlord_property_detail",
                property_id=allocation.room.property_id,
            )

        form = MoveInForm(request.POST)
        if not form.is_valid():
            errors = " ".join(
                error
                for field_errors in form.errors.values()
                for error in field_errors
            )
            messages.error(request, errors)
            return redirect(
                "landlord_property_detail",
                property_id=allocation.room.property_id,
            )

        allocation.move_in_date = form.cleaned_data["move_in_date"]
        allocation.move_in_recorded_at = timezone.now()
        allocation.save(
            update_fields=("move_in_date", "move_in_recorded_at")
        )

    messages.success(request, "Student move-in date recorded.")
    return redirect(
        "landlord_property_detail",
        property_id=allocation.room.property_id,
    )

@login_required
@require_POST
def landlord_record_move_out(request, allocation_id):
    if (
        request.user.role != User.Role.LANDLORD
        or request.user.approval_status != ApprovalStatus.APPROVED
    ):
        raise PermissionDenied(
            "Only approved landlords can record student move-outs."
        )

    with transaction.atomic():
        allocation = get_object_or_404(
            Allocation.objects.select_for_update().filter(
                room__property__landlord=request.user,
                active_student__isnull=False,
            ).select_related("room"),
            pk=allocation_id,
        )

        property_id = allocation.room.property_id

        if allocation.move_in_date is None:
            messages.error(
                request,
                "Move-in must be recorded before recording move-out.",
            )
            return redirect(
                "landlord_property_detail",
                property_id=property_id,
            )

        if allocation.move_out_date is not None:
            messages.error(
                request,
                "A move-out date has already been recorded.",
            )
            return redirect(
                "landlord_property_detail",
                property_id=property_id,
            )

        form = MoveOutForm(
            request.POST,
            move_in_date=allocation.move_in_date,
        )

        if not form.is_valid():
            errors = " ".join(
                error
                for field_errors in form.errors.values()
                for error in field_errors
            )
            messages.error(request, errors)
            return redirect(
                "landlord_property_detail",
                property_id=property_id,
            )

        allocation.move_out_date = form.cleaned_data["move_out_date"]
        allocation.move_out_recorded_at = timezone.now()
        allocation.active_student = None

        allocation.save(
            update_fields=(
                "move_out_date",
                "move_out_recorded_at",
                "active_student",
            )
        )

        _sync_room_status(allocation.room)

    messages.success(
        request,
        "Student move-out recorded and room availability updated.",
    )
    return redirect(
        "landlord_property_detail",
        property_id=property_id,
    )

    
@login_required
def student_accommodation_list(request):
    if request.user.role != User.Role.STUDENT:
        raise PermissionDenied("Student access is required.")

    properties = Property.objects.filter(
        approval_status=Property.ApprovalStatus.APPROVED,
    ).prefetch_related("images")
    return render(
        request,
        "rooms/student_property_list.html",
        {"properties": properties},
    )


@login_required
def student_accommodation_detail(request, property_id):
    if request.user.role != User.Role.STUDENT:
        raise PermissionDenied("Student access is required.")

    property_instance = get_object_or_404(
        Property.objects.filter(
            approval_status=Property.ApprovalStatus.APPROVED,
        )
        .prefetch_related("images")
        .prefetch_related(
            Prefetch(
                "rooms",
                queryset=Room.objects.filter(
                    is_active=True,
                    status=Room.Status.AVAILABLE,
                ),
                to_attr="available_rooms",
            )
        ),
        pk=property_id,
    )
    pending_room_ids = set(
        RoomRequest.objects.filter(
            student=request.user,
            status=RoomRequest.Status.PENDING,
            room__property=property_instance,
        ).values_list("room_id", flat=True)
    )
    return render(
        request,
        "rooms/student_property_detail.html",
        {
            "property": property_instance,
            "pending_room_ids": pending_room_ids,
            "has_active_allocation": Allocation.objects.filter(
                student=request.user,
                active_student=request.user,
            ).exists(),
        },
    )


@login_required
@require_POST
def student_room_request_create(request, room_id):
    if request.user.role != User.Role.STUDENT:
        raise PermissionDenied("Student access is required.")

    with transaction.atomic():
        student = User.objects.select_for_update().get(pk=request.user.pk)
        room = get_object_or_404(
            Room.objects.select_for_update()
            .select_related("property")
            .filter(pk=room_id),
            pk=room_id,
        )
        return_to_property = redirect(
            "student_accommodation_detail",
            property_id=room.property_id,
        )

        if Allocation.objects.filter(active_student=student).exists():
            messages.error(
                request,
                "You already have an active room allocation and cannot request another room.",
            )
            return return_to_property
        if room.property.approval_status != Property.ApprovalStatus.APPROVED:
            messages.error(request, "This property is not approved for requests.")
            return return_to_property
        if not room.is_active or room.status != Room.Status.AVAILABLE:
            messages.error(request, "This room is no longer available to request.")
            return return_to_property
        if RoomRequest.objects.filter(
            student=student,
            room=room,
            status=RoomRequest.Status.PENDING,
        ).exists():
            messages.info(request, "You already have a pending request for this room.")
            return return_to_property

        RoomRequest.objects.create(
            student=student,
            room=room,
            pending_room=room,
        )
        property_name = room.property.property_name
        room_label = "Room {}".format(room.room_number)
        create_notification(
            student,
            "Room request submitted",
            "Your request for {} at {} has been submitted.".format(
                room_label,
                property_name,
            ),
            "SmartRent: Room request submitted",
            "Your request for {} at {} has been submitted and is pending review."
            .format(room_label, property_name),
        )
        create_notification(
            room.property.landlord,
            "New room request",
            "{} requested {} at {}. Review the request in your landlord workspace."
            .format(student.get_full_name() or student.username, room_label, property_name),
            "SmartRent: New room request",
            "{} requested {} at {}. Sign in to SmartRent to review the request."
            .format(student.get_full_name() or student.username, room_label, property_name),
        )

    messages.success(request, "Your room request has been submitted.")
    return redirect("student_room_request_list")


@login_required
def student_room_request_list(request):
    if request.user.role != User.Role.STUDENT:
        raise PermissionDenied("Student access is required.")

    requests = RoomRequest.objects.filter(student=request.user).select_related(
        "room",
        "room__property",
    )
    allocation = (
        Allocation.objects.filter(active_student=request.user)
        .select_related("room", "room__property")
        .first()
    )
    return render(
        request,
        "rooms/student_room_requests.html",
        {"room_requests": requests, "allocation": allocation},
    )


@login_required
@require_POST
def student_room_request_cancel(request, request_id):
    if request.user.role != User.Role.STUDENT:
        raise PermissionDenied("Student access is required.")

    with transaction.atomic():
        student = User.objects.select_for_update().get(pk=request.user.pk)
        room_request = get_object_or_404(
            RoomRequest.objects.select_for_update().filter(student=student),
            pk=request_id,
        )
        if room_request.status != RoomRequest.Status.PENDING:
            messages.error(
                request,
                "Only pending room requests can be cancelled.",
            )
        else:
            room_request.status = RoomRequest.Status.CANCELLED
            room_request.pending_room = None
            room_request.decided_at = timezone.now()
            room_request.save(
                update_fields=("status", "pending_room", "decided_at")
            )
            messages.success(request, "Your room request has been cancelled.")

    return redirect("student_room_request_list")


@login_required
def landlord_room_request_list(request):
    if (
        request.user.role != User.Role.LANDLORD
        or request.user.approval_status != ApprovalStatus.APPROVED
    ):
        raise PermissionDenied(
            "Only approved landlord accounts can view room requests."
        )

    room_requests = RoomRequest.objects.filter(
        room__property__landlord=request.user,
    ).select_related("student", "room", "room__property")
    return render(
        request,
        "rooms/landlord_room_requests.html",
        {"room_requests": room_requests},
    )


@login_required
@require_POST
def landlord_room_request_decide(request, request_id):
    if (
        request.user.role != User.Role.LANDLORD
        or request.user.approval_status != ApprovalStatus.APPROVED
    ):
        raise PermissionDenied(
            "Only approved landlord accounts can process room requests."
        )

    decision = request.POST.get("decision")
    if decision not in (
        RoomRequest.Status.APPROVED,
        RoomRequest.Status.REJECTED,
    ):
        messages.error(request, "Select a valid request decision.")
        return redirect("landlord_room_request_list")

    request_reference = (
        RoomRequest.objects.filter(
            room__property__landlord=request.user,
            pk=request_id,
        )
        .values("student_id", "room_id")
        .first()
    )
    if request_reference is None:
        raise Http404("Room request not found.")

    with transaction.atomic():
        student = User.objects.select_for_update().get(
            pk=request_reference["student_id"],
        )
        room = get_object_or_404(
            Room.objects.select_for_update()
            .select_related("property")
            .filter(property__landlord=request.user),
            pk=request_reference["room_id"],
        )
        room_request = get_object_or_404(
            RoomRequest.objects.select_for_update().filter(
                room=room,
                student=student,
            ),
            pk=request_id,
        )
        if room_request.status != RoomRequest.Status.PENDING:
            messages.error(request, "This room request has already been decided.")
            return redirect("landlord_room_request_list")

        if decision == RoomRequest.Status.REJECTED:
            room_request.status = RoomRequest.Status.REJECTED
            room_request.pending_room = None
            room_request.rejection_reason = request.POST.get(
                "rejection_reason",
                "",
            ).strip()
            room_request.decided_at = timezone.now()
            room_request.save(
                update_fields=(
                    "status",
                    "pending_room",
                    "rejection_reason",
                    "decided_at",
                )
            )
            property_name = room.property.property_name
            room_label = "Room {}".format(room.room_number)
            rejection_reason = (
                " Reason: {}".format(room_request.rejection_reason)
                if room_request.rejection_reason
                else ""
            )
            create_notification(
                student,
                "Room request not approved",
                "Your request for {} at {} was not approved.{}".format(
                    room_label,
                    property_name,
                    rejection_reason,
                ),
                "SmartRent: Room request update",
                "Your request for {} at {} was not approved.{}".format(
                    room_label,
                    property_name,
                    rejection_reason,
                ),
            )
            messages.success(request, "The room request was rejected.")
            return redirect("landlord_room_request_list")

        if room.property.approval_status != Property.ApprovalStatus.APPROVED:
            messages.error(
                request,
                "The property must be approved before a room can be allocated.",
            )
            return redirect("landlord_room_request_list")
        if not room.is_active:
            messages.error(request, "An inactive room cannot be allocated.")
            return redirect("landlord_room_request_list")
        if room.status == Room.Status.MAINTENANCE:
            messages.error(request, "A room under maintenance cannot be allocated.")
            return redirect("landlord_room_request_list")
        if Allocation.objects.filter(active_student=student).exists():
            messages.error(
                request,
                "This student already has an active allocation. The request remains pending.",
            )
            return redirect("landlord_room_request_list")

        active_allocation_count = Allocation.objects.filter(
            room=room,
            active_student__isnull=False,
        ).count()
        if active_allocation_count >= room.capacity:
            messages.error(
                request,
                "This room has reached its capacity. The request remains pending.",
            )
            _sync_room_status(room)
            return redirect("landlord_room_request_list")

        Allocation.objects.create(
            student=student,
            active_student=student,
            room=room,
            room_request=room_request,
        )
        room_request.status = RoomRequest.Status.APPROVED
        room_request.pending_room = None
        room_request.decided_at = timezone.now()
        room_request.save(
            update_fields=("status", "pending_room", "decided_at")
        )
        _sync_room_status(room)

        property_name = room.property.property_name
        room_label = "Room {}".format(room.room_number)
        create_notification(
            student,
            "Room request approved",
            "Your request for {} at {} was approved. Your room allocation is confirmed."
            .format(room_label, property_name),
            "SmartRent: Room request approved and allocation confirmed",
            "Your request for {} at {} was approved and your allocation is confirmed."
            .format(room_label, property_name),
        )

        other_requests = RoomRequest.objects.select_for_update().filter(
            student=student,
            status=RoomRequest.Status.PENDING,
        ).exclude(pk=room_request.pk)
        for other_request in other_requests.select_related("room__property"):
            other_request.status = RoomRequest.Status.CANCELLED
            other_request.pending_room = None
            other_request.decided_at = timezone.now()
            other_request.save(
                update_fields=("status", "pending_room", "decided_at")
            )
            create_notification(
                student,
                "Pending room request cancelled",
                "Your pending request for Room {} at {} was cancelled because you received another room allocation."
                .format(
                    other_request.room.room_number,
                    other_request.room.property.property_name,
                ),
            )

    messages.success(
        request,
        "The room request was approved and the student has been allocated the room.",
    )
    return redirect("landlord_room_request_list")


@login_required
def notification_list(request):
    notifications = Notification.objects.filter(recipient=request.user)
    return render(
        request,
        "rooms/notification_list.html",
        {"notifications": notifications},
    )


@login_required
@require_POST
def notification_mark_read(request, notification_id):
    notification = get_object_or_404(
        Notification.objects.filter(recipient=request.user),
        pk=notification_id,
    )
    if not notification.is_read:
        notification.is_read = True
        notification.read_at = timezone.now()
        notification.save(update_fields=("is_read", "read_at"))
    return redirect("notification_list")


@login_required
def landlord_property_edit(request, property_id):
    if (
        request.user.role != User.Role.LANDLORD
        or request.user.approval_status != ApprovalStatus.APPROVED
    ):
        raise PermissionDenied(
            "Only approved landlord accounts can edit their properties."
        )

    property_instance = get_object_or_404(
        Property.objects.filter(landlord=request.user).prefetch_related("images"),
        pk=property_id,
    )

    if request.method == "POST":
        form = PropertyUpdateForm(
            request.POST,
            request.FILES,
            instance=property_instance,
            landlord=request.user,
        )
        if form.is_valid():
            additional_images = form.cleaned_data["additional_images"]
            images_to_remove = form.cleaned_data["remove_images"]
            details_changed = any(
                field in form.changed_data
                for field in ("property_name", "location", "description")
            )
            try:
                with transaction.atomic():
                    if (
                        details_changed
                        and property_instance.approval_status
                        == Property.ApprovalStatus.APPROVED
                    ):
                        property_instance.approval_status = (
                            Property.ApprovalStatus.PENDING
                        )

                    property_instance = form.save(commit=False)
                    property_instance.landlord = request.user
                    property_instance.full_clean(validate_constraints=False)
                    property_instance.save()

                    for gallery_image in images_to_remove:
                        image_file = gallery_image.image
                        gallery_image.delete()
                        transaction.on_commit(
                            lambda image_file=image_file: image_file.delete(
                                save=False
                            )
                        )
                    for image in additional_images:
                        PropertyImage.objects.create(
                            property=property_instance,
                            image=image,
                        )
            except IntegrityError:
                form.add_error(
                    None,
                    "A property with this name and location is already "
                    "registered under your account.",
                )
            else:
                messages.success(request, "Property updated successfully.")
                return redirect(
                    "landlord_property_detail",
                    property_id=property_instance.pk,
                )
    else:
        form = PropertyUpdateForm(
            instance=property_instance,
            landlord=request.user,
        )

    return render(
        request,
        "rooms/property_edit_form.html",
        {"form": form, "property": property_instance},
    )


@login_required
def room_edit(request, room_id):
    if (
        request.user.role != User.Role.LANDLORD
        or request.user.approval_status != ApprovalStatus.APPROVED
    ):
        raise PermissionDenied(
            "Only approved landlord accounts can edit rooms."
        )

    room_queryset = (
        Room.objects.select_related("property").filter(
            property__landlord=request.user,
            is_active=True,
        )
    )
    room = get_object_or_404(room_queryset, pk=room_id)

    if request.method == "POST":
        try:
            with transaction.atomic():
                room = get_object_or_404(
                    room_queryset.select_for_update(),
                    pk=room_id,
                )
                form = RoomUpdateForm(
                    request.POST,
                    request.FILES,
                    instance=room,
                )
                if form.is_valid():
                    form.save()
                    _sync_room_status(room)
        except IntegrityError:
            form.add_error(
                "room_number",
                "A room with this number already exists in this property.",
            )
        else:
            if form.is_valid():
                messages.success(request, "Room updated successfully.")
                return redirect("landlord_room_list")
    else:
        form = RoomUpdateForm(instance=room)

    return render(request, "rooms/room_edit_form.html", {"form": form, "room": room})


def _room_has_active_allocation(room):
    return Allocation.objects.filter(
        room=room,
        active_student__isnull=False,
    ).exists()


@login_required
def room_deactivate(request, room_id):
    if (
        request.user.role != User.Role.LANDLORD
        or request.user.approval_status != ApprovalStatus.APPROVED
    ):
        raise PermissionDenied(
            "Only approved landlord accounts can deactivate rooms."
        )

    if request.method == "POST":
        with transaction.atomic():
            room = get_object_or_404(
                Room.objects.select_related("property")
                .select_for_update()
                .filter(property__landlord=request.user),
                pk=room_id,
            )
            if not room.is_active:
                return redirect("landlord_room_list")
            elif _room_has_active_allocation(room):
                messages.error(
                    request,
                    "This room cannot be deactivated while it has an active "
                    "accommodation allocation.",
                )
            else:
                room.is_active = False
                room.save(update_fields=("is_active",))
                messages.success(request, "Room deactivated successfully.")
        return redirect("landlord_room_list")

    room = get_object_or_404(
        Room.objects.select_related("property").filter(
            property__landlord=request.user,
        ),
        pk=room_id,
    )
    return render(request, "rooms/room_deactivate_confirm.html", {"room": room})


@login_required
@require_POST
def room_reactivate(request, room_id):
    if (
        request.user.role != User.Role.LANDLORD
        or request.user.approval_status != ApprovalStatus.APPROVED
    ):
        raise PermissionDenied(
            "Only approved landlord accounts can reactivate rooms."
        )

    with transaction.atomic():
        room = get_object_or_404(
            Room.objects.select_for_update().filter(
                property__landlord=request.user,
            ),
            pk=room_id,
        )
        if not room.is_active:
            room.is_active = True
            room.save(update_fields=("is_active",))
            _sync_room_status(room)
            messages.success(request, "Room reactivated successfully.")
    return redirect("landlord_room_list")
