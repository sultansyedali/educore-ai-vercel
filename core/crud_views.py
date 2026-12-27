"""Portal CRUD: Add / Edit / Remove (soft delete) / Undo for every module.

One generic engine driven by the KINDS registry below. Rules (Ali's order,
27 Dec 2026):
- Only roles with "full" access to the module in the Super Head visibility
  matrix may add/edit/remove. "view" roles see no buttons and direct POSTs
  are blocked. Student and Guardian portals NEVER get edit routes.
- Remove is always a soft delete (is_deleted flag) with an Undo button in
  the success banner. Nothing is hard-deleted from the portal.
- Every action is audit-logged. Every object lookup is tenant-scoped, so
  another institution's record is a 404, never editable.
- Teachers may only touch LMS items in their own courses.
"""
from datetime import datetime, time as dtime
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.text import slugify

from . import models as m
from . import visibility as vis
from .portal_views import _shell, _forbidden
from .views import get_tenant, get_role, teacher_staff

# Field spec: (name, label, kind, required, extra)
# kind: text/email/tel/textarea/number/decimal/date/time/datetime/select/fk/checkbox
# extra: choices list for select, model name for fk.
def F(name, label, kind="text", required=True, extra=None):
    return (name, label, kind, required, extra)

STAFF_ROLES = [("teacher", "Teacher"), ("admin", "Admin"), ("accountant", "Accountant"),
               ("principal", "Principal"), ("director", "Director"), ("other", "Other")]
AUDIENCES = [("all", "Everyone"), ("students", "Students"), ("teachers", "Teachers"), ("guardians", "Guardians")]

KINDS = {
    # kind: (model, module, label, list-slug candidates, fields)
    "staff": (m.Staff, "students", "Staff Member", ["staff"], [
        F("full_name", "Full Name"), F("role_type", "Role", "select", True, STAFF_ROLES),
        F("email", "Email", "email", False), F("phone", "Phone", "tel", False),
        F("department", "Department", "text", False), F("subject", "Subject Taught", "text", False),
        F("salary", "Monthly Salary (PKR)", "decimal", False)]),
    "student": (m.Student, "students", "Student", ["students"], [
        F("full_name", "Full Name"), F("admission_no", "Admission No"),
        F("grade", "Class", "fk", False, "GradeLevel"), F("section", "Section", "fk", False, "Section"),
        F("status", "Status", "select", True, [("active", "Active"), ("inactive", "Inactive"), ("graduated", "Graduated")]),
        F("date_of_birth", "Date of Birth", "date", False),
        F("guardian_name", "Guardian Name", "text", False), F("guardian_phone", "Guardian Phone", "tel", False)]),
    "guardian": (m.Guardian, "students", "Guardian", ["students"], [
        F("full_name", "Full Name"), F("phone", "Phone", "tel", False), F("email", "Email", "email", False)]),
    "grade": (m.GradeLevel, "students", "Class", ["classes", "students"], [
        F("name", "Class Name (e.g. Grade 10)")]),
    "section": (m.Section, "students", "Section", ["classes", "students"], [
        F("grade", "Class", "fk", True, "GradeLevel"), F("name", "Section Name (e.g. A)")]),
    "subject": (m.Subject, "students", "Subject", ["classes", "students"], [
        F("name", "Subject Name"), F("code", "Code (e.g. MATH)")]),
    "room": (m.Room, "timetable", "Room", ["classes", "timetable"], [
        F("name", "Room Name"), F("code", "Code"), F("capacity", "Capacity", "number", False)]),
    "admission": (m.AdmissionApplication, "admissions", "Admission Application", ["admissions"], [
        F("applicant_name", "Applicant Name"), F("grade", "Class Applied For", "fk", False, "GradeLevel"),
        F("source", "Source", "select", True, [("manual", "Manual / Walk-in"), ("online", "Online")])]),
    "feestructure": (m.FeeStructure, "fees", "Fee Structure", ["fee-structures", "fees"], [
        F("name", "Name"), F("grade", "Class", "fk", False, "GradeLevel"),
        F("item_name", "First Fee Item (e.g. Monthly Tuition)", "text", False),
        F("item_amount", "Item Amount (PKR)", "decimal", False)]),
    "feeitem": (m.FeeItem, "fees", "Fee Item", ["fee-structures", "fees"], [
        F("structure", "Fee Structure", "fk", True, "FeeStructure"),
        F("name", "Item Name"), F("amount", "Amount (PKR)", "decimal")]),
    "invoice": (m.Invoice, "fees", "Invoice", ["invoices", "fees"], [
        F("student", "Student", "fk", True, "Student"),
        F("issue_date", "Issue Date", "date"), F("due_date", "Due Date", "date"),
        F("line_description", "Fee Description (e.g. Monthly Tuition)"),
        F("line_amount", "Amount (PKR)", "decimal")]),
    "payrollperiod": (m.PayrollPeriod, "payroll", "Payroll Period", ["payroll"], [
        F("month", "Month (1-12)", "number"), F("year", "Year", "number"),
        F("status", "Status", "select", True, [("draft", "Draft"), ("approved", "Approved"), ("paid", "Paid")])]),
    "staffsalary": (m.StaffSalary, "payroll", "Staff Salary", ["payroll"], [
        F("staff", "Staff Member", "fk", True, "Staff"), F("basic_salary", "Basic Salary (PKR)", "decimal")]),
    "exam": (m.Exam, "exams", "Exam", ["exams", "results"], [
        F("name", "Exam Name (e.g. Final Term 2026)"),
        F("exam_type", "Type", "select", True, [("midterm", "Mid Term"), ("final", "Final Term"), ("quiz", "Quiz"), ("monthly", "Monthly Test")]),
        F("start_date", "Start Date", "date", False), F("end_date", "End Date", "date", False),
        F("status", "Status", "select", True, [("draft", "Draft"), ("published", "Published")])]),
    "examsubject": (m.ExamSubject, "exams", "Exam Paper", ["exams", "marks", "results"], [
        F("exam", "Exam", "fk", True, "Exam"), F("subject", "Subject", "fk", True, "Subject"),
        F("section", "Class Section", "fk", True, "Section"),
        F("max_marks", "Maximum Marks", "decimal"), F("pass_marks", "Pass Marks", "decimal"),
        F("exam_date", "Exam Date", "date", False)]),
    "timetable": (m.TimetableSlot, "timetable", "Timetable Period", ["timetable"], [
        F("section", "Class Section", "fk", True, "Section"), F("subject", "Subject", "fk", True, "Subject"),
        F("teacher", "Teacher", "fk", True, "Staff"), F("room", "Room", "fk", True, "Room"),
        F("weekday", "Day", "select", True, [(str(i), d) for i, d in enumerate(
            ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"])]),
        F("period_number", "Period Number", "number"),
        F("start_time", "Start Time", "time"), F("end_time", "End Time", "time")]),
    "announcement": (m.Announcement, "announcements", "Announcement", ["announcements"], [
        F("title", "Title"), F("body", "Message", "textarea"),
        F("audience", "Audience", "select", True, AUDIENCES)]),
    "course": (m.CourseSpace, "lms", "Course", ["lms"], [
        F("title", "Course Title"), F("subject", "Subject", "fk", True, "Subject"),
        F("section", "Class Section", "fk", True, "Section"), F("teacher", "Teacher", "fk", False, "Staff"),
        F("description", "Description", "textarea", False),
        F("is_published", "Published (students can see it)", "checkbox", False)]),
    "assignment": (m.Assignment, "lms", "Assignment", ["assignments", "lms"], [
        F("course_space", "Course", "fk", True, "CourseSpace"), F("title", "Title"),
        F("instructions", "Instructions", "textarea", False),
        F("due_date", "Due Date & Time", "datetime"), F("max_marks", "Maximum Marks", "decimal")]),
    "quiz": (m.Quiz, "lms", "Quiz", ["assignments", "lms"], [
        F("course_space", "Course", "fk", True, "CourseSpace"), F("title", "Quiz Title"),
        F("description", "Description", "textarea", False)]),
    "quizquestion": (m.QuizQuestion, "lms", "Quiz Question", ["assignments", "lms"], [
        F("quiz", "Quiz", "fk", True, "Quiz"), F("question_text", "Question", "textarea"),
        F("opt1", "Option 1"), F("opt2", "Option 2"), F("opt3", "Option 3", "text", False),
        F("opt4", "Option 4", "text", False),
        F("correct_option", "Correct Option", "select", True,
          [("0", "Option 1"), ("1", "Option 2"), ("2", "Option 3"), ("3", "Option 4")])]),
    "libraryitem": (m.LibraryItem, "operations", "Library Book", ["operations"], [
        F("title", "Book Title"), F("author", "Author", "text", False),
        F("isbn", "ISBN", "text", False), F("category", "Category", "text", False),
        F("total_copies", "Total Copies", "number")]),
    "loan": (m.Loan, "operations", "Book Issue", ["operations"], [
        F("item", "Book", "fk", True, "LibraryItem"),
        F("student", "Student (borrower)", "fk", False, "Student"),
        F("staff", "Staff (borrower, if not student)", "fk", False, "Staff"),
        F("issue_date", "Issue Date", "date"), F("due_date", "Due Date", "date")]),
    "hostel": (m.Hostel, "operations", "Hostel", ["operations"], [
        F("name", "Hostel Name"),
        F("gender", "For", "select", True, [("boys", "Boys"), ("girls", "Girls"), ("mixed", "Mixed")])]),
    "hostelroom": (m.HostelRoom, "operations", "Hostel Room", ["operations"], [
        F("hostel", "Hostel", "fk", True, "Hostel"), F("room_number", "Room Number"),
        F("capacity", "Capacity (beds)", "number")]),
    "roomallocation": (m.RoomAllocation, "operations", "Room Allocation", ["operations"], [
        F("student", "Student", "fk", True, "Student"), F("room", "Room", "fk", True, "HostelRoom"),
        F("check_in", "Check-in Date", "date")]),
    "vehicle": (m.Vehicle, "operations", "Vehicle", ["operations"], [
        F("registration", "Registration Number"),
        F("vehicle_type", "Type", "select", True, [("bus", "Bus"), ("van", "Van"), ("car", "Car"), ("rickshaw", "Rickshaw"), ("other", "Other")]),
        F("capacity", "Capacity", "number"), F("driver_name", "Driver Name", "text", False)]),
    "route": (m.TransportRoute, "operations", "Transport Route", ["operations"], [
        F("name", "Route Name"), F("description", "Description", "textarea", False)]),
    "routestop": (m.RouteStop, "operations", "Route Stop", ["operations"], [
        F("route", "Route", "fk", True, "TransportRoute"), F("name", "Stop Name"),
        F("order", "Stop Order", "number")]),
    "transportallocation": (m.TransportAllocation, "operations", "Transport Allocation", ["operations"], [
        F("student", "Student", "fk", True, "Student"), F("route", "Route", "fk", True, "TransportRoute"),
        F("vehicle", "Vehicle", "fk", True, "Vehicle"), F("stop_name", "Boarding Stop", "text", False)]),
    "inventory": (m.InventoryItem, "operations", "Inventory Item", ["operations"], [
        F("name", "Item Name"), F("category", "Category", "text", False),
        F("unit", "Unit (pcs, kg, boxes...)", "text", False),
        F("low_stock_threshold", "Low Stock Warning Below", "number", False),
        F("initial_quantity", "Opening Quantity (new items)", "number", False)]),
    "stockmovement": (m.StockMovement, "operations", "Stock In / Out", ["operations"], [
        F("item", "Item", "fk", True, "InventoryItem"),
        F("movement_type", "Movement", "select", True,
          [("in", "Stock In (add)"), ("out", "Stock Out (remove)"), ("adjustment", "Adjustment (set exact count)")]),
        F("quantity", "Quantity", "number"), F("reason", "Reason", "text", False)]),
    "certificatetemplate": (m.CertificateTemplate, "certificates", "Certificate Type", ["certificates"], [
        F("name", "Name (e.g. Certificate of Appreciation)"),
        F("cert_type", "Type", "select", True, [("merit", "Merit"), ("character", "Character"), ("leaving", "School Leaving"), ("other", "Other")]),
        F("body_template", "Certificate Text", "textarea", False)]),
    "institution": (m.Tenant, "institutions", "Institution", ["institutions"], [
        F("name", "Institution Name"), F("slug", "Short Code (slug)", "text", False),
        F("plan", "Plan", "fk", False, "Plan"),
        F("subscription_status", "Subscription", "select", True,
          [("trial", "Trial"), ("active", "Active"), ("suspended", "Suspended"), ("cancelled", "Cancelled")]),
        F("currency", "Currency", "text", False)]),
}

VIRTUAL_FIELDS = {"salary", "guardian_name", "guardian_phone", "item_name", "item_amount",
                  "line_description", "line_amount", "initial_quantity",
                  "opt1", "opt2", "opt3", "opt4"}
NO_ADD = {"stockmovement"}  # add-only kinds handled below (no edit/delete)
ADD_ONLY = {"stockmovement", "loan", "roomallocation", "transportallocation"}
# Special remove/undo semantics instead of plain soft delete:
SPECIAL = {"payment": (m.Payment, "fees", "Payment", ["payments", "invoices", "fees"]),
           "certificate": (m.IssuedCertificate, "certificates", "Certificate", ["certificates"])}


def _list_slug(portal, candidates):
    slugs = [s for s, _l, _mod, _mono in vis.PORTAL_PAGES.get(portal, [])]
    for c in candidates:
        if c in slugs:
            return c
    return None


def _list_url(portal, candidates):
    slug = _list_slug(portal, candidates)
    return f"/portal/{portal}/{slug}/" if slug else f"/portal/{portal}/dashboard/"


def _success_undo(request, text, undo_url):
    messages.success(request, text)
    request.session["undo_action"] = {"url": undo_url}


def _fk_options(tenant, model_name, request=None, role=None):
    model = getattr(m, model_name)
    if model_name == "Plan":
        return list(model.objects.all().order_by("name"))
    qs = model.objects.filter(tenant=tenant, is_deleted=False)
    if model_name == "Student":
        qs = qs.filter(status="active").order_by("full_name")
    elif model_name == "Staff":
        qs = qs.order_by("full_name")
    elif model_name == "Section":
        qs = qs.select_related("grade").order_by("grade__name", "name")
    elif model_name == "CourseSpace" and role == "teacher":
        staff = teacher_staff(request, tenant)
        qs = qs.filter(teacher=staff) if staff else qs.none()
    elif model_name == "Quiz" and role == "teacher":
        staff = teacher_staff(request, tenant)
        qs = qs.filter(course_space__teacher=staff) if staff else qs.none()
    return list(qs[:500])


def _fk_label(obj):
    if isinstance(obj, m.Section):
        return f"{obj.grade.name} {obj.name}"
    if isinstance(obj, m.Student):
        return f"{obj.full_name} ({obj.admission_no})"
    if isinstance(obj, m.HostelRoom):
        return f"{obj.hostel.name} — Room {obj.room_number} ({obj.available_beds} bed(s) free)"
    if isinstance(obj, m.LibraryItem):
        return f"{obj.title} ({obj.copies_available} available)"
    if isinstance(obj, m.CourseSpace):
        return f"{obj.title} — {obj.section.grade.name} {obj.section.name}"
    return str(obj)


def _teacher_owns(request, tenant, kind, obj):
    """Teachers only edit LMS items inside their own courses."""
    staff = teacher_staff(request, tenant)
    if staff is None:
        return False
    if kind == "course":
        return obj.teacher_id == staff.pk
    if kind in ("assignment", "quiz"):
        return obj.course_space.teacher_id == staff.pk
    if kind == "quizquestion":
        return obj.quiz.course_space.teacher_id == staff.pk
    return True


def _parse_value(spec, raw, tenant, request, role):
    name, _label, kind, required, extra = spec
    raw = (raw or "").strip() if isinstance(raw, str) else raw
    if kind == "checkbox":
        return raw in ("on", "true", "1", True), None
    if raw in ("", None):
        if required:
            return None, "This field is required."
        # Blank text columns are NOT NULL in the DB: store "" not None.
        return ("" if kind in ("text", "email", "tel", "textarea") else None), None
    try:
        if kind == "number":
            return int(raw), None
        if kind == "decimal":
            return Decimal(raw), None
        if kind == "date":
            return datetime.strptime(raw, "%Y-%m-%d").date(), None
        if kind == "time":
            return datetime.strptime(raw, "%H:%M").time(), None
        if kind == "datetime":
            dt = datetime.fromisoformat(raw)
            return (timezone.make_aware(dt) if timezone.is_naive(dt) else dt), None
        if kind == "select":
            valid = [str(c[0]) for c in extra]
            if str(raw) not in valid:
                return None, "Please choose a valid option."
            # numeric select values (weekday, correct_option) become ints
            return (int(raw) if str(raw).isdigit() and name in ("weekday", "correct_option") else raw), None
        if kind == "fk":
            model = getattr(m, extra)
            if extra == "Plan":
                obj = model.objects.filter(pk=raw).first()
            else:
                obj = model.objects.filter(pk=raw, tenant=tenant, is_deleted=False).first()
            if obj is None:
                return None, "Please choose a valid option."
            return obj, None
        if kind == "email" and "@" not in raw:
            return None, "Please enter a valid email address."
        return raw, None
    except (ValueError, InvalidOperation):
        return None, "Please enter a valid value."


def _initial_value(spec, obj, tenant):
    name, _label, kind, _req, _extra = spec
    if obj is None:
        defaults = {"issue_date": timezone.localdate(), "due_date": timezone.localdate(),
                    "check_in": timezone.localdate(), "status": "active",
                    "subscription_status": "trial", "currency": "PKR", "unit": "pcs"}
        return defaults.get(name, "")
    if name == "salary":
        sal = m.StaffSalary.objects.filter(tenant=tenant, staff=obj, is_deleted=False).first()
        return sal.basic_salary if sal else ""
    if name in ("guardian_name", "guardian_phone"):
        link = m.GuardianStudentLink.objects.filter(tenant=tenant, student=obj, is_deleted=False) \
            .select_related("guardian").first()
        if not link:
            return ""
        return link.guardian.full_name if name == "guardian_name" else link.guardian.phone
    if name in ("line_description", "line_amount"):
        line = obj.lines.filter(is_deleted=False).order_by("id").first()
        if not line:
            return ""
        return line.description if name == "line_description" else line.amount
    if name in ("item_name", "item_amount", "initial_quantity"):
        return ""
    if name.startswith("opt"):
        idx = int(name[-1]) - 1
        opts = obj.options if isinstance(obj.options, list) else []
        return opts[idx] if idx < len(opts) else ""
    value = getattr(obj, name, "")
    if kind == "fk":
        return getattr(obj, name + "_id", "") or ""
    if kind == "datetime" and value:
        return timezone.localtime(value).strftime("%Y-%m-%dT%H:%M")
    if kind == "date" and value:
        return value.isoformat()
    if kind == "time" and value:
        return value.strftime("%H:%M")
    return value if value is not None else ""


def _apply_virtual(request, tenant, kind, obj, values, created):
    """Side records that ride along with the main form (salary, guardian...)."""
    if kind == "staff" and values.get("salary") is not None:
        m.StaffSalary.objects.update_or_create(
            tenant=tenant, staff=obj, defaults={"basic_salary": values["salary"], "is_deleted": False})
    if kind == "student" and values.get("guardian_name"):
        guardian, _ = m.Guardian.objects.get_or_create(
            tenant=tenant, full_name=values["guardian_name"], is_deleted=False,
            defaults={"phone": values.get("guardian_phone") or ""})
        if values.get("guardian_phone") and guardian.phone != values["guardian_phone"]:
            guardian.phone = values["guardian_phone"]
            guardian.save(update_fields=["phone"])
        m.GuardianStudentLink.objects.get_or_create(
            tenant=tenant, guardian=guardian, student=obj,
            defaults={"relation": "Parent", "is_deleted": False})
    if kind == "feestructure" and values.get("item_name") and values.get("item_amount") is not None:
        m.FeeItem.objects.create(tenant=tenant, structure=obj,
                                 name=values["item_name"], amount=values["item_amount"])
    if kind == "invoice" and values.get("line_description"):
        line = obj.lines.filter(is_deleted=False).order_by("id").first()
        if line and not created:
            line.description = values["line_description"]
            line.amount = values["line_amount"] or line.amount
            line.save(update_fields=["description", "amount"])
        elif created or not line:
            m.InvoiceLine.objects.create(tenant=tenant, invoice=obj,
                                         description=values["line_description"],
                                         amount=values["line_amount"] or Decimal("0"))
    if kind == "inventory" and created and values.get("initial_quantity"):
        m.StockMovement.objects.create(tenant=tenant, item=obj, movement_type="in",
                                       quantity=values["initial_quantity"],
                                       reason="Opening stock", created_by=request.user)
    if kind == "quizquestion":
        opts = [values.get(f"opt{i}") for i in range(1, 5)]
        obj.options = [o for o in opts if o]
        if obj.correct_option >= len(obj.options):
            obj.correct_option = 0
        obj.save(update_fields=["options", "correct_option"])


def _guard_manage(request, portal, kind):
    """Return (tenant, role, spec, error_response)."""
    tenant = get_tenant(request)
    role = get_role(request, tenant)
    if role is None:
        return tenant, role, None, render(request, "core/portal/no_access.html", status=403)
    if vis.portal_for_role(role) != portal:
        return tenant, role, None, _forbidden(request, portal, "dashboard")
    spec = KINDS.get(kind) or SPECIAL.get(kind)
    if spec is None:
        raise Http404("Unknown record type")
    # Student/Guardian portals are view + print only — never edit routes.
    if role in ("student", "guardian"):
        return tenant, role, spec, _forbidden(request, portal, "dashboard")
    module = spec[1]
    if not vis.can_use(role, module):
        return tenant, role, spec, _forbidden(request, portal, "dashboard")
    return tenant, role, spec, None


@login_required
def manage_form(request, portal, kind, obj_id=None):
    """Add (obj_id None) or Edit one record."""
    tenant, role, spec, err = _guard_manage(request, portal, kind)
    if err:
        return err
    if kind in SPECIAL:
        raise Http404("This record cannot be edited here")
    model, module, label, candidates, fields = spec
    if obj_id is not None and kind in ADD_ONLY:
        raise Http404("This record cannot be edited")
    obj = None
    if obj_id is not None:
        if kind == "institution":
            obj = get_object_or_404(model, pk=obj_id)
        else:
            obj = get_object_or_404(model, pk=obj_id, tenant=tenant, is_deleted=False)
        if role == "teacher" and not _teacher_owns(request, tenant, kind, obj):
            return _forbidden(request, portal, "dashboard")
    errors = {}
    posted = {}
    if request.method == "POST":
        values = {}
        for fspec in fields:
            raw = request.POST.get(fspec[0])
            posted[fspec[0]] = raw if raw is not None else ""
            value, error = _parse_value(fspec, raw, tenant, request, role)
            if error:
                errors[fspec[0]] = error
            values[fspec[0]] = value
        # Teacher LMS scope: course must be their own.
        if role == "teacher" and kind in ("assignment", "quiz") and values.get("course_space") is not None:
            staff = teacher_staff(request, tenant)
            if staff is None or values["course_space"].teacher_id != staff.pk:
                errors["course_space"] = "You can only add this to your own course."
        if role == "teacher" and kind == "quizquestion" and values.get("quiz") is not None:
            staff = teacher_staff(request, tenant)
            if staff is None or values["quiz"].course_space.teacher_id != staff.pk:
                errors["quiz"] = "You can only add questions to your own quiz."
        if kind == "loan" and bool(values.get("student")) == bool(values.get("staff")):
            errors["student"] = "Choose exactly one borrower: a student or a staff member."
        if not errors:
            created = obj is None
            if created:
                obj = model()
                if kind != "institution":
                    obj.tenant = tenant
            for fspec in fields:
                if fspec[0] in VIRTUAL_FIELDS:
                    continue
                setattr(obj, fspec[0], values[fspec[0]])
            if kind == "institution" and not obj.slug:
                base = slugify(obj.name) or "institution"
                slug, n = base, 2
                while m.Tenant.objects.filter(slug=slug).exclude(pk=obj.pk).exists():
                    slug = f"{base}-{n}"; n += 1
                obj.slug = slug
            if kind == "course" and role == "teacher":
                obj.teacher = teacher_staff(request, tenant)
            if kind == "assignment" and created:
                obj.created_by = request.user
            if kind == "stockmovement":
                obj.created_by = request.user
            try:
                with transaction.atomic():
                    obj.save()
                    _apply_virtual(request, tenant, kind, obj, values, created)
            except (ValidationError, IntegrityError) as exc:
                detail = "; ".join(exc.messages) if hasattr(exc, "messages") else \
                    "A record with these details already exists. Please change the highlighted details and try again."
                errors["__all__"] = detail
                obj = None if created else obj
            else:
                action = "create" if created else "update"
                m.AuditEvent.log(tenant if kind != "institution" else obj,
                                 request.user, f"{kind}.{action}", obj)
                messages.success(request, f"{label} {'added' if created else 'updated'}: {obj}")
                return redirect(_list_url(portal, candidates))
    rows = []
    for fspec in fields:
        name, flabel, fkind, required, extra = fspec
        value = posted.get(name) if request.method == "POST" else _initial_value(fspec, obj, tenant)
        row = {"name": name, "label": flabel, "kind": fkind, "required": required,
               "value": value, "error": errors.get(name, "")}
        if fkind == "select":
            row["options"] = [{"value": str(c[0]), "label": c[1],
                               "selected": str(value) == str(c[0])} for c in extra]
        elif fkind == "fk":
            row["options"] = [{"value": str(o.pk), "label": _fk_label(o),
                               "selected": str(value) == str(o.pk)}
                              for o in _fk_options(tenant, extra, request, role)]
        rows.append(row)
    slug = _list_slug(portal, candidates) or "dashboard"
    ctx = _shell(request, portal, slug, f"{'Edit' if obj else 'Add'} {label}")
    ctx.update({"rows": rows, "label": label, "obj": obj, "kind": kind,
                "form_error": errors.get("__all__", ""),
                "back_url": _list_url(portal, candidates)})
    return render(request, "core/portal/crud_form.html", ctx)


@login_required
def manage_delete(request, portal, kind, obj_id):
    """Remove = soft delete (or reverse/revoke for payment/certificate)."""
    tenant, role, spec, err = _guard_manage(request, portal, kind)
    if err:
        return err
    if request.method != "POST":
        raise Http404("Not found")
    model, module, label, candidates = spec[0], spec[1], spec[2], spec[3]
    if kind == "institution":
        obj = get_object_or_404(model, pk=obj_id, is_deleted=False)
    else:
        obj = get_object_or_404(model, pk=obj_id, tenant=tenant, is_deleted=False)
    if role == "teacher" and kind in ("course", "assignment", "quiz", "quizquestion") \
            and not _teacher_owns(request, tenant, kind, obj):
        return _forbidden(request, portal, "dashboard")
    undo_url = f"/portal/{portal}/manage/{kind}/{obj.pk}/undo/"
    if kind == "payment":
        if obj.is_reversed:
            messages.error(request, "This payment is already reversed.")
        else:
            obj.is_reversed = True
            obj.save(update_fields=["is_reversed"])
            m.AuditEvent.log(tenant, request.user, "payment.reverse", obj)
            _success_undo(request, f"Payment of PKR {obj.amount} reversed. The invoice balance is updated.", undo_url)
    elif kind == "certificate":
        if obj.status == "revoked":
            messages.error(request, "This certificate is already revoked.")
        else:
            obj.status = "revoked"
            obj.save(update_fields=["status"])
            m.AuditEvent.log(tenant, request.user, "certificate.revoke", obj)
            _success_undo(request, f"Certificate {obj.serial_number} revoked.", undo_url)
    else:
        obj.is_deleted = True
        obj.deleted_at = timezone.now()
        obj.save(update_fields=["is_deleted", "deleted_at"])
        m.AuditEvent.log(tenant if kind != "institution" else obj,
                         request.user, f"{kind}.delete", obj)
        _success_undo(request, f"{label} removed: {obj}.", undo_url)
    return redirect(_list_url(portal, candidates))


@login_required
def manage_undo(request, portal, kind, obj_id):
    """Undo a remove/reverse/revoke — restores the record."""
    tenant, role, spec, err = _guard_manage(request, portal, kind)
    if err:
        return err
    if request.method != "POST":
        raise Http404("Not found")
    model, module, label, candidates = spec[0], spec[1], spec[2], spec[3]
    if kind == "institution":
        obj = get_object_or_404(model, pk=obj_id)
    else:
        obj = get_object_or_404(model, pk=obj_id, tenant=tenant)
    if kind == "payment":
        obj.is_reversed = False
        obj.save(update_fields=["is_reversed"])
        m.AuditEvent.log(tenant, request.user, "payment.restore", obj)
        messages.success(request, f"Payment of PKR {obj.amount} restored.")
    elif kind == "certificate":
        obj.status = "issued"
        obj.save(update_fields=["status"])
        m.AuditEvent.log(tenant, request.user, "certificate.restore", obj)
        messages.success(request, f"Certificate {obj.serial_number} is valid again.")
    else:
        obj.is_deleted = False
        obj.deleted_at = None
        obj.save(update_fields=["is_deleted", "deleted_at"])
        m.AuditEvent.log(tenant if kind != "institution" else obj,
                         request.user, f"{kind}.restore", obj)
        messages.success(request, f"{label} restored: {obj}.")
    return redirect(_list_url(portal, candidates))


@login_required
def manage_action(request, portal, kind, obj_id, action):
    """Small state actions: loan return/undo-return, admission undo-decision."""
    tenant, role, spec, err = _guard_manage(request, portal, kind)
    if err:
        return err
    if request.method != "POST":
        raise Http404("Not found")
    model, module, label, candidates = spec[0], spec[1], spec[2], spec[3]
    obj = get_object_or_404(model, pk=obj_id, tenant=tenant, is_deleted=False)
    if kind == "loan" and action == "return":
        try:
            obj.return_book()
            m.AuditEvent.log(tenant, request.user, "loan.return", obj)
            _success_undo(request, f"Book returned: {obj.item.title}. Fine: PKR {obj.fine_amount}.",
                          f"/portal/{portal}/manage/loan/{obj.pk}/action/undo-return/")
        except ValidationError as exc:
            messages.error(request, "; ".join(exc.messages))
    elif kind == "loan" and action == "undo-return":
        obj.return_date = None
        obj.fine_amount = Decimal("0.00")
        obj.save(update_fields=["return_date", "fine_amount"])
        m.AuditEvent.log(tenant, request.user, "loan.undo_return", obj)
        messages.success(request, f"Return undone: {obj.item.title} is issued again.")
    elif kind == "admission" and action == "undo-decision":
        if obj.status in ("approved", "rejected"):
            obj.status = "pending"
            obj.save(update_fields=["status"])
            m.AuditEvent.log(tenant, request.user, "admission.undo_decision", obj)
            messages.success(request, f"{obj.applicant_name} is back to Pending.")
        else:
            messages.error(request, "Only an approved/rejected application can be moved back to Pending.")
    elif kind == "roomallocation" and action == "checkout":
        obj.check_out = timezone.localdate()
        obj.save(update_fields=["check_out"])
        m.AuditEvent.log(tenant, request.user, "roomallocation.checkout", obj)
        _success_undo(request, f"{obj.student.full_name} checked out of Room {obj.room.room_number}.",
                      f"/portal/{portal}/manage/roomallocation/{obj.pk}/action/undo-checkout/")
    elif kind == "roomallocation" and action == "undo-checkout":
        obj.check_out = None
        try:
            obj.save(update_fields=["check_out"])
            m.AuditEvent.log(tenant, request.user, "roomallocation.undo_checkout", obj)
            messages.success(request, f"{obj.student.full_name} is back in Room {obj.room.room_number}.")
        except ValidationError as exc:
            messages.error(request, "; ".join(exc.messages))
    else:
        raise Http404("Unknown action")
    return redirect(_list_url(portal, candidates))
