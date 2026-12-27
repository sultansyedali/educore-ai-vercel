"""Server-rendered role portals for EduCore AI.

One main app; every role gets its own portal (own dashboard, own menu, own
pages). A page a role may not see is never rendered: the menu omits it and
direct access returns 403. Visibility comes from core.visibility (Super
Head controlled matrix). All data is scoped server-side by tenant + role
(own record for students, own children for guardians, own classes for
teachers). No backend/API details are exposed in any template.
"""
from decimal import Decimal
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from . import models as m
from . import visibility as vis
from .views import (
    get_tenant, get_role, own_student, guardian_children, teacher_staff,
    teacher_section_ids, _attendance_data, _fee_data, _at_risk_rows,
    _ai_classify_question, _ai_permission, _ai_answer, _ai_log,
    AI_SUPPORTED_QUESTIONS, AI_INTENT_SOURCES,
)

WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _initials(name):
    parts = [p for p in (name or "?").split() if p]
    return "".join(p[0] for p in parts[:2]).upper() or "?"


def _shell(request, portal, slug, title):
    tenant = get_tenant(request)
    role = get_role(request, tenant)
    display = request.user.get_full_name() or request.user.username
    announcements = []
    bell = 0
    if tenant is not None:
        announcements = list(m.Announcement.objects.filter(tenant=tenant, is_deleted=False).order_by("-created_at")[:5])
        bell = m.Announcement.objects.filter(tenant=tenant, is_deleted=False).count()
        bell += m.Event.objects.filter(tenant=tenant, is_deleted=False, starts_at__gte=timezone.now()).count()
    subscription_banner = None
    # Subscription sirf Admin + Super Head ko nazar aye (Ali, 27 Dec 2026):
    # teacher/accountant/student/guardian ko banner bhi nahi.
    if tenant is not None and role == "admin":
        from .subscriptions import current_subscription
        sub = current_subscription(tenant)
        if sub is not None and sub.status in ("expired", "expiring_soon"):
            subscription_banner = sub
    return {
        "subscription_banner": subscription_banner,
        "portal": portal, "portal_title": vis.PORTAL_TITLES.get(portal, "Portal"),
        "role": role, "role_label": vis.ROLE_LABELS.get(role, role or ""),
        "tenant": tenant, "tenant_name": tenant.name if tenant else "EduCore AI",
        # Plan/subscription sirf Admin + Super Head ko (Ali, 27 Dec 2026)
        "plan_name": tenant.plan.name if tenant and tenant.plan and role in ("admin", "super_head") else "",
        "display_name": display, "username": request.user.username,
        "initials": _initials(display), "menu": vis.menu_for(role, portal),
        "active_slug": slug, "page_title": title,
        "bell_count": bell, "bell_items": announcements,
        "today": timezone.localdate(),
        "can_use": lambda module: vis.can_use(role, module),
        # Edit buttons: full-access roles only; student/guardian never.
        "can_edit": {mod: (role not in ("student", "guardian") and vis.can_use(role, mod))
                     for mod in vis.MODULE_KEYS},
        "undo_action": request.session.pop("undo_action", None),
    }


def _forbidden(request, portal, slug):
    # Always render inside the visitor's own portal so another portal's
    # menu/title never leaks on the Access Restricted page.
    role = get_role(request, get_tenant(request))
    own_portal = vis.portal_for_role(role) if role else portal
    ctx = _shell(request, own_portal, slug, "Access Restricted")
    return render(request, "core/portal/forbidden.html", ctx, status=403)


def _guard(request, portal, slug):
    """Return (tenant, role, error_response). Enforces portal + matrix."""
    tenant = get_tenant(request)
    role = get_role(request, tenant)
    if role is None:
        return tenant, role, render(request, "core/portal/no_access.html", status=403)
    if vis.portal_for_role(role) != portal:
        return tenant, role, _forbidden(request, portal, slug)
    module = vis.page_module(portal, slug)
    if module is None:
        raise Http404("Page not found")
    if not vis.can_see(role, module):
        return tenant, role, _forbidden(request, portal, slug)
    return tenant, role, None


def _require_full(request, portal, slug, module):
    role = get_role(request, get_tenant(request))
    if vis.can_use(role, module):
        return None
    return _forbidden(request, portal, slug)


# ---------------- shared data helpers ----------------

def institution_kpis(tenant):
    today = timezone.localdate()
    records = m.AttendanceRecord.objects.filter(tenant=tenant, session__date=today)
    att = round(records.filter(status__in=["present", "late"]).count() * 100 / records.count(), 1) if records.exists() else 0
    fees = _fee_data(tenant)
    return {
        "students": m.Student.objects.filter(tenant=tenant, status="active", is_deleted=False).count(),
        "staff": m.Staff.objects.filter(tenant=tenant, is_deleted=False).count(),
        "attendance_today": att,
        "admissions_pending": m.AdmissionApplication.objects.filter(tenant=tenant, status="pending", is_deleted=False).count(),
        "fees": fees,
    }


def student_identity(tenant, student):
    if student is None:
        return None
    result = m.StudentResult.objects.filter(tenant=tenant, student=student, status="published").order_by("-exam_id").first()
    att = _attendance_data(tenant, student)
    fees = _fee_data(tenant, student)
    return {"student": student, "result": result, "attendance": att, "fees": fees,
            "initials": _initials(student.full_name)}


def timetable_grid(tenant, section=None, teacher=None):
    qs = m.TimetableSlot.objects.filter(tenant=tenant, is_deleted=False).select_related("subject", "teacher", "room", "section", "section__grade")
    if section is not None:
        qs = qs.filter(section=section)
    if teacher is not None:
        qs = qs.filter(teacher=teacher)
    days = []
    for wd in range(6):
        slots = [s for s in qs if s.weekday == wd]
        slots.sort(key=lambda s: s.start_time)
        days.append({"name": WEEKDAY_NAMES[wd], "slots": slots})
    return days


def upcoming_events(tenant):
    return list(m.Event.objects.filter(tenant=tenant, is_deleted=False, starts_at__gte=timezone.now()).order_by("starts_at")[:5])


def recent_announcements(tenant, limit=5):
    return list(m.Announcement.objects.filter(tenant=tenant, is_deleted=False).order_by("-created_at")[:limit])


def course_cards(tenant, courses, student=None):
    cards = []
    for c in courses:
        assignments = list(c.assignments.filter(is_deleted=False))
        submitted = graded = 0
        if student is not None:
            subs = {s.assignment_id: s for s in m.Submission.objects.filter(tenant=tenant, student=student, assignment__in=assignments)}
            submitted = len(subs)
            graded = sum(1 for s in subs.values() if s.status == "graded")
        lessons = m.Lesson.objects.filter(tenant=tenant, is_deleted=False, module__course_space=c).count()
        cards.append({
            "course": c, "lessons": lessons,
            "modules": c.modules.filter(is_deleted=False).count(), "assignments": len(assignments),
            "quizzes": c.quizzes.filter(is_deleted=False).count(), "submitted": submitted, "graded": graded,
            "progress": round(submitted * 100 / len(assignments)) if assignments else 0,
            "initials": _initials(c.subject.name),
        })
    return cards


# ---------------- dashboards ----------------

def dash_student(request, portal, tenant, role):
    stu = own_student(request, tenant)
    ctx = _shell(request, portal, "dashboard", "Dashboard")
    ident = student_identity(tenant, stu)
    courses = []
    assignments_due = []
    if stu is not None and stu.section_id:
        spaces = m.CourseSpace.objects.filter(tenant=tenant, is_deleted=False, is_published=True, section_id=stu.section_id).select_related("subject", "teacher", "section", "section__grade")
        courses = course_cards(tenant, spaces, stu)
        done = set(m.Submission.objects.filter(tenant=tenant, student=stu).values_list("assignment_id", flat=True))
        assignments_due = [a for a in m.Assignment.objects.filter(tenant=tenant, is_deleted=False, course_space__in=spaces).select_related("course_space").order_by("due_date") if a.pk not in done][:5]
    ctx.update({"ident": ident, "courses": courses, "assignments_due": assignments_due,
                "events": upcoming_events(tenant), "announcements": recent_announcements(tenant)})
    return render(request, "core/portal/dash_student.html", ctx)


def dash_guardian(request, portal, tenant, role):
    children = list(guardian_children(request, tenant).select_related("grade", "section", "section__grade"))
    ctx = _shell(request, portal, "dashboard", "Dashboard")
    ctx.update({"children": [student_identity(tenant, c) for c in children],
                "events": upcoming_events(tenant), "announcements": recent_announcements(tenant)})
    return render(request, "core/portal/dash_guardian.html", ctx)


def teacher_classes(tenant, staff):
    """Sections this teacher teaches, with attendance + pass/fail per class."""
    if staff is None:
        return []
    section_ids = sorted(set(
        list(m.TimetableSlot.objects.filter(tenant=tenant, teacher=staff).values_list("section_id", flat=True))
        + list(m.CourseSpace.objects.filter(tenant=tenant, teacher=staff).values_list("section_id", flat=True))))
    classes = []
    for sec in m.Section.objects.filter(tenant=tenant, pk__in=section_ids).select_related("grade"):
        students = m.Student.objects.filter(tenant=tenant, section=sec, status="active", is_deleted=False)
        records = m.AttendanceRecord.objects.filter(tenant=tenant, session__section=sec)
        att = round(records.filter(status__in=["present", "late"]).count() * 100 / records.count(), 1) if records.exists() else 0
        results = m.StudentResult.objects.filter(tenant=tenant, section=sec)
        latest_exam = results.order_by("-exam_id").values_list("exam_id", flat=True).first()
        passed = failed = 0
        if latest_exam:
            passed = results.filter(exam_id=latest_exam, passed=True).count()
            failed = results.filter(exam_id=latest_exam, passed=False).count()
        subjects = sorted(set(m.TimetableSlot.objects.filter(tenant=tenant, teacher=staff, section=sec).values_list("subject__name", flat=True))
                          | set(m.CourseSpace.objects.filter(tenant=tenant, teacher=staff, section=sec).values_list("subject__name", flat=True)))
        classes.append({"section": sec, "students": students.count(), "attendance": att,
                        "passed": passed, "failed": failed, "subjects": subjects})
    return classes


def dash_teacher(request, portal, tenant, role):
    staff = teacher_staff(request, tenant)
    ctx = _shell(request, portal, "dashboard", "Dashboard")
    today_wd = timezone.localdate().weekday()
    today_slots = []
    if staff is not None:
        today_slots = list(m.TimetableSlot.objects.filter(tenant=tenant, teacher=staff, weekday=today_wd)
                           .select_related("subject", "room", "section", "section__grade").order_by("start_time"))
    pending = m.Submission.objects.filter(tenant=tenant, status="submitted",
                                          assignment__course_space__teacher=staff).count() if staff else 0
    ctx.update({"staff": staff, "classes": teacher_classes(tenant, staff),
                "today_slots": today_slots, "today_name": WEEKDAY_NAMES[today_wd],
                "pending_grading": pending, "announcements": recent_announcements(tenant)})
    return render(request, "core/portal/dash_teacher.html", ctx)


def dash_accountant(request, portal, tenant, role):
    ctx = _shell(request, portal, "dashboard", "Dashboard")
    fees = _fee_data(tenant)
    invoices = list(m.Invoice.objects.filter(tenant=tenant, is_deleted=False).select_related("student").prefetch_related("lines", "payments").order_by("-issue_date", "-id")[:8])
    payments = list(m.Payment.objects.filter(tenant=tenant, is_deleted=False).select_related("invoice", "invoice__student", "receipt").order_by("-received_at", "-id")[:8])
    period = m.PayrollPeriod.objects.filter(tenant=tenant, is_deleted=False).order_by("-year", "-month").first()
    slips = list(m.Payslip.objects.filter(tenant=tenant, is_deleted=False, period=period).select_related("staff")) if period else []
    ctx.update({"fees": fees, "invoices": invoices, "payments": payments,
                "period": period, "payslips": slips,
                "payroll_net": sum((s.net_pay for s in slips), Decimal("0.00")),
                "announcements": recent_announcements(tenant)})
    return render(request, "core/portal/dash_accountant.html", ctx)


def dash_management(request, portal, tenant, role):
    ctx = _shell(request, portal, "dashboard", "Dashboard")
    kpis = institution_kpis(tenant)
    results = list(m.StudentResult.objects.filter(tenant=tenant, is_deleted=False).select_related("student", "exam").order_by("-percentage")[:5])
    pending_admissions = list(m.AdmissionApplication.objects.filter(tenant=tenant, status="pending", is_deleted=False).select_related("grade").order_by("-created_at")[:5])
    draft_exams = list(m.Exam.objects.filter(tenant=tenant, is_deleted=False).order_by("-id")[:5])
    ctx.update({"kpis": kpis, "top_results": results, "pending_admissions": pending_admissions,
                "exams": draft_exams, "events": upcoming_events(tenant),
                "announcements": recent_announcements(tenant),
                "at_risk_count": len(_at_risk_rows(tenant))})
    return render(request, "core/portal/dash_management.html", ctx)


def dash_super(request, portal, tenant, role):
    from .subscriptions import ensure_auto_reminders, expiring_or_expired, current_subscription
    ensure_auto_reminders(actor=request.user)
    ctx = _shell(request, portal, "dashboard", "Dashboard")
    institutions = []
    total_students = 0
    total_revenue = Decimal("0.00")
    for t in m.Tenant.objects.filter(is_deleted=False).select_related("plan").order_by("name"):
        students = m.Student.objects.filter(tenant=t, status="active", is_deleted=False).count()
        fees = _fee_data(t)
        total_students += students
        total_revenue += Decimal(fees["collected"])
        institutions.append({"tenant": t, "students": students,
                             "staff": m.Staff.objects.filter(tenant=t, is_deleted=False).count(), "fees": fees,
                             "subscription": current_subscription(t)})
    ctx.update({"subscription_alerts": expiring_or_expired(),
                "institutions": institutions, "total_students": total_students,
                "total_revenue": total_revenue,
                "audit": list(m.AuditEvent.objects.select_related("tenant", "actor").order_by("-created_at")[:8])})
    return render(request, "core/portal/dash_super.html", ctx)


DASHBOARDS = {
    "student": dash_student, "guardian": dash_guardian, "teacher": dash_teacher,
    "accountant": dash_accountant, "admin": dash_management,
    "super-head": dash_super,
}


# ---------------- module pages ----------------

def page_students(request, portal, tenant, role):
    ctx = _shell(request, portal, "students", "Students")
    qs = m.Student.objects.filter(tenant=tenant, is_deleted=False).select_related("grade", "section", "section__grade").order_by("full_name")
    if role == "teacher":
        qs = qs.filter(section_id__in=teacher_section_ids(request, tenant))
    rows = []
    for stu in qs:
        att = _attendance_data(tenant, stu)
        fees = _fee_data(tenant, stu) if vis.can_see(role, "fees") else None
        rows.append({"student": stu, "attendance": att, "fees": fees, "initials": _initials(stu.full_name)})
    ctx.update({"rows": rows})
    return render(request, "core/portal/students.html", ctx)


def page_staff(request, portal, tenant, role):
    ctx = _shell(request, portal, "staff", "Staff")
    salaries = {ss.staff_id: ss.basic_salary for ss in
                m.StaffSalary.objects.filter(tenant=tenant, is_deleted=False)}
    rows = [{"staff": st, "salary": salaries.get(st.pk)}
            for st in m.Staff.objects.filter(tenant=tenant, is_deleted=False).order_by("full_name")]
    ctx.update({"staff_rows": rows, "staff": [r["staff"] for r in rows]})
    return render(request, "core/portal/staff.html", ctx)


def page_classes_manage(request, portal, tenant, role):
    """Management: classes, sections, subjects and rooms (Add/Edit/Remove)."""
    if portal == "teacher":
        return page_classes(request, portal, tenant, role)
    ctx = _shell(request, portal, "classes", "Classes & Subjects")
    grades = []
    for g in m.GradeLevel.objects.filter(tenant=tenant, is_deleted=False).order_by("name"):
        grades.append({"grade": g,
                       "sections": list(g.sections.filter(is_deleted=False).order_by("name")),
                       "students": m.Student.objects.filter(tenant=tenant, grade=g, status="active", is_deleted=False).count()})
    ctx.update({"grades": grades,
                "subjects": list(m.Subject.objects.filter(tenant=tenant, is_deleted=False).order_by("name")),
                "rooms": list(m.Room.objects.filter(tenant=tenant, is_deleted=False).order_by("code"))})
    return render(request, "core/portal/classes_manage.html", ctx)


def page_admissions(request, portal, tenant, role):
    if request.method == "POST":
        err = _require_full(request, portal, "admissions", "admissions")
        if err:
            return err
        app = get_object_or_404(m.AdmissionApplication, pk=request.POST.get("application"), tenant=tenant, is_deleted=False)
        action = request.POST.get("action")
        if action == "approve" and app.status == "pending":
            app.status = "approved"; app.save(update_fields=["status"])
            m.AuditEvent.log(tenant, request.user, "admission.approve", app)
            messages.success(request, f"{app.applicant_name} approved.")
        elif action == "reject" and app.status == "pending":
            app.status = "rejected"; app.save(update_fields=["status"])
            m.AuditEvent.log(tenant, request.user, "admission.reject", app)
            messages.success(request, f"{app.applicant_name} rejected.")
        elif action == "convert" and app.status in ("pending", "approved"):
            student = app.convert()
            m.AuditEvent.log(tenant, request.user, "admission.convert", student)
            messages.success(request, f"{app.applicant_name} enrolled as {student.admission_no}.")
        return redirect(f"/portal/{portal}/admissions/")
    ctx = _shell(request, portal, "admissions", "Admissions")
    ctx.update({"applications": list(m.AdmissionApplication.objects.filter(tenant=tenant, is_deleted=False)
                                     .select_related("grade").order_by("-created_at")),
                "can_act": vis.can_use(role, "admissions")})
    return render(request, "core/portal/admissions.html", ctx)


def _scoped_students(request, tenant, role):
    """Students whose records this role may look at on shared pages."""
    if role == "student":
        stu = own_student(request, tenant)
        return [stu] if stu else []
    if role == "guardian":
        return list(guardian_children(request, tenant))
    return []


def page_attendance(request, portal, tenant, role):
    ctx = _shell(request, portal, "attendance", "Attendance")
    if portal in ("student", "guardian"):
        cards = []
        for stu in _scoped_students(request, tenant, role):
            records = list(m.AttendanceRecord.objects.filter(tenant=tenant, student=stu)
                           .select_related("session").order_by("-session__date")[:15])
            cards.append({"student": stu, "attendance": _attendance_data(tenant, stu), "records": records})
        ctx.update({"cards": cards})
        return render(request, "core/portal/attendance_own.html", ctx)
    # management / teacher overview
    sections = m.Section.objects.filter(tenant=tenant, is_deleted=False).select_related("grade")
    if role == "teacher":
        sections = sections.filter(pk__in=teacher_section_ids(request, tenant))
    rows = []
    for sec in sections:
        records = m.AttendanceRecord.objects.filter(tenant=tenant, session__section=sec)
        pct = round(records.filter(status__in=["present", "late"]).count() * 100 / records.count(), 1) if records.exists() else 0
        rows.append({"section": sec, "students": m.Student.objects.filter(tenant=tenant, section=sec, status="active", is_deleted=False).count(),
                     "attendance": pct, "records": records.count()})
    student_rows = []
    stu_qs = m.Student.objects.filter(tenant=tenant, status="active", is_deleted=False).select_related("grade", "section", "section__grade").order_by("full_name")
    if role == "teacher":
        stu_qs = stu_qs.filter(section_id__in=teacher_section_ids(request, tenant))
    today_status = {r.student_id: r.status for r in m.AttendanceRecord.objects.filter(
        tenant=tenant, session__date=timezone.localdate())}
    for stu in stu_qs:
        student_rows.append({"student": stu, "attendance": _attendance_data(tenant, stu),
                             "today_status": today_status.get(stu.pk, "not marked")})
    ctx.update({"rows": rows, "student_rows": student_rows})
    return render(request, "core/portal/attendance_overview.html", ctx)


def page_mark_attendance(request, portal, tenant, role):
    """Teacher: pick class + date, mark present/absent/late/leave, save."""
    staff = teacher_staff(request, tenant)
    if role == "teacher":
        sections = list(m.Section.objects.filter(tenant=tenant, is_deleted=False, pk__in=teacher_section_ids(request, tenant)).select_related("grade"))
    else:
        sections = list(m.Section.objects.filter(tenant=tenant, is_deleted=False).select_related("grade").order_by("grade__name", "name"))
    section = None
    sec_id = request.POST.get("section") or request.GET.get("section")
    if sec_id:
        section = next((s for s in sections if str(s.pk) == str(sec_id)), None)
    if section is None and sections:
        section = sections[0]
    date_raw = request.POST.get("date") or request.GET.get("date") or str(timezone.localdate())
    try:
        from datetime import date as _d
        y, mo, d = [int(x) for x in date_raw.split("-")]
        day = _d(y, mo, d)
    except Exception:
        day = timezone.localdate()
    if request.method == "POST" and section is not None:
        err = _require_full(request, portal, "attendance", "attendance")
        if err:
            return err
        session, _ = m.AttendanceSession.objects.get_or_create(
            tenant=tenant, grade=section.grade, section=section, date=day,
            defaults={"taken_by": request.user})
        marked = 0
        for stu in m.Student.objects.filter(tenant=tenant, section=section, status="active", is_deleted=False):
            status = request.POST.get(f"status_{stu.pk}")
            if status not in ("present", "absent", "late", "leave"):
                continue
            record, created = m.AttendanceRecord.objects.get_or_create(
                tenant=tenant, session=session, student=stu, defaults={"status": status})
            if not created and record.status != status:
                record.status = status
                record.correction_reason = "Corrected by class teacher"
                record.save(update_fields=["status", "correction_reason"])
            marked += 1
        m.AuditEvent.log(tenant, request.user, "attendance.mark", session)
        messages.success(request, f"Attendance saved for {section.grade.name} {section.name} — {marked} students marked.")
        return redirect(f"/portal/{portal}/attendance/?mark=1&section={section.pk}&date={day}")
    students = []
    if section is not None:
        existing = {r.student_id: r.status for r in m.AttendanceRecord.objects.filter(
            tenant=tenant, session__section=section, session__date=day)}
        for stu in m.Student.objects.filter(tenant=tenant, section=section, status="active", is_deleted=False).order_by("full_name"):
            students.append({"student": stu, "status": existing.get(stu.pk, "present"),
                             "attendance": _attendance_data(tenant, stu)})
    ctx = _shell(request, portal, "attendance", "Mark Attendance")
    ctx.update({"sections": sections, "section": section, "day": day, "students": students})
    return render(request, "core/portal/mark_attendance.html", ctx)


def page_fees(request, portal, tenant, role, slug="fees"):
    ctx = _shell(request, portal, slug, "Fees & Invoices")
    qs = m.Invoice.objects.filter(tenant=tenant, is_deleted=False).select_related("student").prefetch_related("lines", "payments").order_by("-issue_date", "-id")
    if portal in ("student", "guardian"):
        ids = [s.pk for s in _scoped_students(request, tenant, role)]
        qs = qs.filter(student_id__in=ids)
    ctx.update({"invoices": list(qs[:60]), "fees": _fee_data(tenant) if portal not in ("student", "guardian") else None})
    return render(request, "core/portal/fees.html", ctx)


def page_invoices(request, portal, tenant, role):
    if request.method == "POST":
        err = _require_full(request, portal, "invoices", "fees")
        if err:
            return err
        invoice = get_object_or_404(m.Invoice, pk=request.POST.get("invoice"), tenant=tenant, is_deleted=False)
        try:
            amount = Decimal(request.POST.get("amount") or "0")
        except Exception:
            amount = Decimal("0")
        if amount <= 0:
            messages.error(request, "Enter a payment amount greater than zero.")
        elif amount > invoice.balance:
            messages.error(request, f"Amount is more than the balance due (PKR {invoice.balance}).")
        else:
            payment = m.Payment.objects.create(tenant=tenant, invoice=invoice, amount=amount,
                                               method=request.POST.get("method", "cash"))
            m.AuditEvent.log(tenant, request.user, "payment.record", payment)
            messages.success(request, f"Payment of PKR {amount} recorded for {invoice.student.full_name}. Receipt {payment.receipt.receipt_no}.")
        return redirect(f"/portal/{portal}/invoices/")
    return page_fees(request, portal, tenant, role, slug="invoices")


def page_payments(request, portal, tenant, role):
    ctx = _shell(request, portal, "payments", "Payments & Receipts")
    ctx.update({"payments": list(m.Payment.objects.filter(tenant=tenant, is_deleted=False)
                                 .select_related("invoice", "invoice__student", "receipt")
                                 .order_by("-received_at", "-id")[:60])})
    return render(request, "core/portal/payments.html", ctx)


def page_fee_structures(request, portal, tenant, role):
    ctx = _shell(request, portal, "fee-structures", "Fee Structures")
    ctx.update({"structures": list(m.FeeStructure.objects.filter(tenant=tenant, is_deleted=False)
                                   .select_related("grade").prefetch_related("items"))})
    return render(request, "core/portal/fee_structures.html", ctx)


def page_payroll(request, portal, tenant, role, slug="payroll"):
    if request.method == "POST":
        action = request.POST.get("action")
        period = get_object_or_404(m.PayrollPeriod, pk=request.POST.get("period"), tenant=tenant, is_deleted=False)
        if action == "generate":
            err = _require_full(request, portal, slug, "payroll")
            if err:
                return err
            slips = period.generate_payslips()
            m.AuditEvent.log(tenant, request.user, "payroll.generate", period)
            messages.success(request, f"Payslips generated for {period} ({len(slips)} staff).")
        elif action == "approve":
            if role not in ("admin", "super_head"):
                return _forbidden(request, portal, slug)
            if period.status == "draft":
                period.status = "approved"
                period.save(update_fields=["status"])
                m.AuditEvent.log(tenant, request.user, "payroll.approve", period)
                messages.success(request, f"Payroll {period} approved.")
        return redirect(f"/portal/{portal}/{slug}/")
    ctx = _shell(request, portal, slug, "Payroll & Payslips")
    periods = list(m.PayrollPeriod.objects.filter(tenant=tenant, is_deleted=False).order_by("-year", "-month"))
    period = periods[0] if periods else None
    slips = list(m.Payslip.objects.filter(tenant=tenant, is_deleted=False, period=period).select_related("staff")) if period else []
    if role == "teacher":
        staff = teacher_staff(request, tenant)
        slips = [s for s in slips if staff and s.staff_id == staff.pk]
    ctx.update({"periods": periods, "period": period, "payslips": slips,
                "salaries": list(m.StaffSalary.objects.filter(tenant=tenant, is_deleted=False).select_related("staff").order_by("staff__full_name")),
                "can_generate": vis.can_use(role, "payroll"),
                "can_approve": role in ("admin", "super_head")})
    return render(request, "core/portal/payroll.html", ctx)


def page_timetable(request, portal, tenant, role):
    ctx = _shell(request, portal, "timetable", "Time Table")
    section = None
    teacher = None
    if portal in ("student", "guardian"):
        students = _scoped_students(request, tenant, role)
        section = students[0].section if students else None
    elif portal == "teacher":
        teacher = teacher_staff(request, tenant)
    else:
        sec_id = request.GET.get("section")
        sections = list(m.Section.objects.filter(tenant=tenant, is_deleted=False).select_related("grade"))
        section = next((s for s in sections if str(s.pk) == str(sec_id)), sections[0] if sections else None)
        ctx["sections"] = sections
    ctx.update({"days": timetable_grid(tenant, section=section, teacher=teacher),
                "section": section, "today_wd": timezone.localdate().weekday()})
    return render(request, "core/portal/timetable.html", ctx)


def page_results(request, portal, tenant, role):
    ctx = _shell(request, portal, "results", "Results & Exams")
    if portal in ("student", "guardian"):
        cards = []
        for stu in _scoped_students(request, tenant, role):
            results = list(m.StudentResult.objects.filter(tenant=tenant, student=stu, status="published")
                           .select_related("exam").order_by("-exam_id"))
            cards.append({"student": stu, "results": results})
        ctx.update({"cards": cards})
        return render(request, "core/portal/results_own.html", ctx)
    exams = list(m.Exam.objects.filter(tenant=tenant, is_deleted=False).order_by("-id"))
    exam = exams[0] if exams else None
    results = []
    if exam:
        qs = m.StudentResult.objects.filter(tenant=tenant, exam=exam).select_related("student").order_by("rank", "-percentage")
        if role == "teacher":
            qs = qs.filter(section_id__in=teacher_section_ids(request, tenant))
        results = list(qs)
    ctx.update({"exams": exams, "exam": exam, "results": results,
                "passed": sum(1 for r in results if r.passed),
                "failed": sum(1 for r in results if not r.passed)})
    return render(request, "core/portal/results.html", ctx)


def page_exams(request, portal, tenant, role):
    """Admin: compute / approve / publish results."""
    if request.method == "POST":
        err = _require_full(request, portal, "exams", "exams")
        if err:
            return err
        exam = get_object_or_404(m.Exam, pk=request.POST.get("exam"), tenant=tenant, is_deleted=False)
        action = request.POST.get("action")
        if action == "compute":
            results = exam.compute_results()
            m.AuditEvent.log(tenant, request.user, "exam.compute_results", exam)
            messages.success(request, f"Results computed for {exam.name} ({len(results)} students).")
        elif action == "approve":
            n = m.StudentResult.objects.filter(tenant=tenant, exam=exam, status="draft").update(status="approved")
            m.AuditEvent.log(tenant, request.user, "exam.approve_results", exam)
            messages.success(request, f"{n} results approved for {exam.name}.")
        elif action == "publish":
            qs = m.StudentResult.objects.filter(tenant=tenant, exam=exam, status="approved")
            if not qs.exists():
                messages.error(request, "Approve the results first, then publish.")
            else:
                n = qs.update(status="published")
                if exam.status != "published":
                    exam.status = "published"
                    exam.save(update_fields=["status"])
                m.AuditEvent.log(tenant, request.user, "exam.publish_results", exam)
                messages.success(request, f"{n} results published for {exam.name}. Students can now see them.")
        return redirect(f"/portal/{portal}/exams/")
    ctx = _shell(request, portal, "exams", "Exams & Results")
    exam_rows = []
    for exam in m.Exam.objects.filter(tenant=tenant, is_deleted=False).order_by("-id"):
        counts = {row["status"]: row["n"] for row in
                  m.StudentResult.objects.filter(tenant=tenant, exam=exam).values("status").annotate(n=Count("id"))}
        exam_rows.append({"exam": exam, "counts": counts})
    exam = exam_rows[0]["exam"] if exam_rows else None
    results = list(m.StudentResult.objects.filter(tenant=tenant, exam=exam)
                   .select_related("student").order_by("rank", "-percentage")) if exam else []
    ctx.update({"exam_rows": exam_rows, "exam": exam, "results": results,
                "papers": list(m.ExamSubject.objects.filter(tenant=tenant, is_deleted=False)
                               .select_related("exam", "subject", "section", "section__grade").order_by("-exam_id", "subject__name"))})
    return render(request, "core/portal/exams.html", ctx)


def page_marks(request, portal, tenant, role):
    """Teacher marks entry: pick exam subject, enter marks for the class."""
    staff = teacher_staff(request, tenant)
    subjects = m.ExamSubject.objects.filter(tenant=tenant, is_deleted=False, exam__is_deleted=False).select_related("exam", "subject", "section", "section__grade")
    if role == "teacher" and staff is not None:
        my_subject_ids = set(m.TimetableSlot.objects.filter(tenant=tenant, teacher=staff).values_list("subject_id", flat=True))
        my_subject_ids |= set(m.CourseSpace.objects.filter(tenant=tenant, teacher=staff).values_list("subject_id", flat=True))
        subjects = subjects.filter(subject_id__in=my_subject_ids, section_id__in=teacher_section_ids(request, tenant))
    subjects = list(subjects.order_by("-exam_id", "subject__name"))
    es = None
    es_id = request.POST.get("exam_subject") or request.GET.get("exam_subject")
    if es_id:
        es = next((x for x in subjects if str(x.pk) == str(es_id)), None)
    if es is None and subjects:
        es = subjects[0]
    if request.method == "POST" and es is not None:
        err = _require_full(request, portal, "marks", "exams")
        if err:
            return err
        saved = 0
        errors = []
        for stu in m.Student.objects.filter(tenant=tenant, section=es.section, status="active", is_deleted=False):
            raw = request.POST.get(f"marks_{stu.pk}")
            if raw is None or str(raw).strip() == "":
                continue
            try:
                value = Decimal(str(raw))
            except Exception:
                errors.append(f"{stu.full_name}: not a number")
                continue
            if value < 0 or value > es.max_marks:
                errors.append(f"{stu.full_name}: marks must be between 0 and {es.max_marks}")
                continue
            m.Mark.objects.update_or_create(tenant=tenant, exam_subject=es, student=stu,
                                            defaults={"marks_obtained": value})
            saved += 1
        m.AuditEvent.log(tenant, request.user, "marks.entry", es)
        if errors:
            messages.error(request, "Some marks were not saved: " + "; ".join(errors))
        messages.success(request, f"Marks saved for {es.subject.name} ({saved} students).")
        return redirect(f"/portal/{portal}/marks/?exam_subject={es.pk}")
    students = []
    if es is not None:
        existing = {mk.student_id: mk.marks_obtained for mk in m.Mark.objects.filter(tenant=tenant, exam_subject=es)}
        for stu in m.Student.objects.filter(tenant=tenant, section=es.section, status="active", is_deleted=False).order_by("full_name"):
            students.append({"student": stu, "marks": existing.get(stu.pk)})
    ctx = _shell(request, portal, "marks", "Marks Entry")
    ctx.update({"subjects": subjects, "es": es, "students": students})
    return render(request, "core/portal/marks.html", ctx)


def page_classes(request, portal, tenant, role):
    staff = teacher_staff(request, tenant)
    ctx = _shell(request, portal, "classes", "My Classes")
    classes = teacher_classes(tenant, staff)
    for c in classes:
        c["students_list"] = list(m.Student.objects.filter(tenant=tenant, section=c["section"], status="active", is_deleted=False).order_by("full_name"))
    ctx.update({"classes": classes, "staff": staff})
    return render(request, "core/portal/classes.html", ctx)


# ---------------- LMS ----------------

def _lms_courses(request, tenant, role):
    qs = m.CourseSpace.objects.filter(tenant=tenant, is_deleted=False).select_related("subject", "section", "section__grade", "teacher")
    if role == "student":
        stu = own_student(request, tenant)
        if stu is None or stu.section_id is None:
            return qs.none()
        return qs.filter(is_published=True, section_id=stu.section_id)
    if role == "teacher":
        staff = teacher_staff(request, tenant)
        return qs.filter(teacher=staff) if staff else qs.none()
    return qs


def page_lms(request, portal, tenant, role):
    ctx = _shell(request, portal, "lms", "LMS")
    stu = own_student(request, tenant) if role == "student" else None
    cards = course_cards(tenant, _lms_courses(request, tenant, role), stu)
    upcoming = []
    if stu is not None:
        done = set(m.Submission.objects.filter(tenant=tenant, student=stu).values_list("assignment_id", flat=True))
        upcoming = [a for a in m.Assignment.objects.filter(tenant=tenant, is_deleted=False, course_space__in=_lms_courses(request, tenant, role))
                    .select_related("course_space").order_by("due_date") if a.pk not in done][:6]
    pending = 0
    if role == "teacher":
        staff = teacher_staff(request, tenant)
        pending = m.Submission.objects.filter(tenant=tenant, status="submitted",
                                              assignment__course_space__teacher=staff).count() if staff else 0
    ctx.update({"cards": cards, "upcoming": upcoming, "pending_grading": pending,
                "total_lessons": sum(c["lessons"] for c in cards),
                "total_assignments": sum(c["assignments"] for c in cards)})
    return render(request, "core/portal/lms.html", ctx)


def page_course(request, portal, tenant, role, course_id):
    course = get_object_or_404(_lms_courses(request, tenant, role), pk=course_id)
    stu = own_student(request, tenant) if role == "student" else None
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "submit" and role == "student" and stu is not None:
            assignment = get_object_or_404(m.Assignment, pk=request.POST.get("assignment"),
                                           tenant=tenant, is_deleted=False, course_space=course)
            existing = m.Submission.objects.filter(tenant=tenant, assignment=assignment, student=stu).first()
            if existing is not None and existing.status == "graded":
                messages.error(request, "This assignment is already graded; resubmission is closed.")
            elif existing is not None:
                existing.submission_text = request.POST.get("submission_text", "")
                existing.submitted_at = timezone.now()
                existing.save()
                m.AuditEvent.log(tenant, request.user, "submission.resubmit", existing)
                messages.success(request, f"Resubmitted: {assignment.title}.")
            else:
                sub = m.Submission.objects.create(
                    tenant=tenant, assignment=assignment, student=stu,
                    submission_text=request.POST.get("submission_text", ""))
                m.AuditEvent.log(tenant, request.user, "submission.create", sub)
                messages.success(request, f"Submitted: {assignment.title}" + (" (late)" if sub.is_late else "") + ".")
            return redirect(f"/portal/{portal}/lms/course/{course.pk}/")
        if action == "quiz" and role == "student" and stu is not None:
            quiz = get_object_or_404(m.Quiz, pk=request.POST.get("quiz"), tenant=tenant, is_deleted=False, course_space=course)
            answers = {}
            for q in quiz.questions.all():
                raw = request.POST.get(f"q_{q.pk}")
                if raw is not None:
                    answers[str(q.pk)] = int(raw)
            attempt = m.QuizAttempt(tenant=tenant, quiz=quiz, student=stu, answers=answers)
            attempt.compute_score()
            attempt.save()
            m.AuditEvent.log(tenant, request.user, "quiz.attempt", attempt)
            messages.success(request, f"Quiz submitted: {attempt.score}/{attempt.total} ({attempt.percentage}%).")
            return redirect(f"/portal/{portal}/lms/course/{course.pk}/")
        return _forbidden(request, portal, "lms")
    modules = []
    for mod in course.modules.filter(is_deleted=False).prefetch_related("lessons").order_by("order"):
        modules.append({"module": mod, "lessons": list(mod.lessons.filter(is_deleted=False).order_by("order"))})
    assignments = []
    for a in course.assignments.filter(is_deleted=False).order_by("due_date"):
        sub = None
        if stu is not None:
            sub = m.Submission.objects.filter(tenant=tenant, assignment=a, student=stu).first()
        assignments.append({"assignment": a, "submission": sub,
                            "submissions": a.submissions.count(),
                            "graded": a.submissions.filter(status="graded").count()})
    quizzes = []
    for quiz in course.quizzes.filter(is_deleted=False).prefetch_related("questions"):
        attempt = None
        if stu is not None:
            attempt = m.QuizAttempt.objects.filter(tenant=tenant, quiz=quiz, student=stu).order_by("-submitted_at").first()
        quizzes.append({"quiz": quiz, "questions": list(quiz.questions.filter(is_deleted=False).order_by("order")), "attempt": attempt})
    ctx = _shell(request, portal, "lms", course.title)
    ctx.update({"course": course, "modules": modules, "assignments": assignments, "quizzes": quizzes})
    return render(request, "core/portal/course.html", ctx)


def page_assignments(request, portal, tenant, role):
    ctx = _shell(request, portal, "assignments", "Assignments")
    if role == "teacher":
        staff = teacher_staff(request, tenant)
        if request.method == "POST":
            err = _require_full(request, portal, "assignments", "lms")
            if err:
                return err
            action = request.POST.get("action")
            if action == "create":
                course = get_object_or_404(m.CourseSpace, pk=request.POST.get("course_space"),
                                           tenant=tenant, teacher=staff)
                from datetime import datetime as _dt
                try:
                    due = timezone.make_aware(_dt.fromisoformat(request.POST.get("due_date")))
                except Exception:
                    messages.error(request, "Please choose a valid due date.")
                    return redirect(f"/portal/{portal}/assignments/")
                a = m.Assignment.objects.create(
                    tenant=tenant, course_space=course, title=request.POST.get("title", "").strip() or "Untitled Assignment",
                    instructions=request.POST.get("instructions", ""), due_date=due,
                    max_marks=Decimal(request.POST.get("max_marks") or "10"), created_by=request.user)
                m.AuditEvent.log(tenant, request.user, "assignment.create", a)
                messages.success(request, f"Assignment uploaded: {a.title}.")
            elif action == "grade":
                sub = get_object_or_404(m.Submission, pk=request.POST.get("submission"), tenant=tenant,
                                        assignment__course_space__teacher=staff)
                try:
                    sub.grade(Decimal(request.POST.get("marks_obtained") or "0"),
                              request.POST.get("feedback", ""), request.user)
                    m.AuditEvent.log(tenant, request.user, "submission.grade", sub)
                    messages.success(request, f"Graded {sub.student.full_name}: {sub.marks_obtained}/{sub.assignment.max_marks}.")
                except Exception as e:
                    messages.error(request, str(e))
            return redirect(f"/portal/{portal}/assignments/")
        courses = list(m.CourseSpace.objects.filter(tenant=tenant, is_deleted=False, teacher=staff).select_related("subject", "section", "section__grade")) if staff else []
        assignments = []
        for a in m.Assignment.objects.filter(tenant=tenant, is_deleted=False, course_space__teacher=staff).select_related("course_space").order_by("due_date") if staff else []:
            subs = list(a.submissions.select_related("student").order_by("student__full_name"))
            assignments.append({"assignment": a, "submissions": subs,
                                "pending": sum(1 for s in subs if s.status == "submitted")})
        quizzes = list(m.Quiz.objects.filter(tenant=tenant, is_deleted=False, course_space__teacher=staff)
                       .select_related("course_space").prefetch_related("questions")) if staff else []
        ctx.update({"courses": courses, "assignments": assignments, "quizzes": quizzes})
        return render(request, "core/portal/assignments_teacher.html", ctx)
    # student
    stu = own_student(request, tenant)
    rows = []
    for a in m.Assignment.objects.filter(tenant=tenant, is_deleted=False, course_space__in=_lms_courses(request, tenant, role)).select_related("course_space").order_by("due_date"):
        sub = m.Submission.objects.filter(tenant=tenant, assignment=a, student=stu).first() if stu else None
        rows.append({"assignment": a, "submission": sub})
    ctx.update({"rows": rows})
    return render(request, "core/portal/assignments_student.html", ctx)


def page_operations(request, portal, tenant, role):
    ctx = _shell(request, portal, "operations", "Operations")
    rooms = list(m.HostelRoom.objects.filter(tenant=tenant, is_deleted=False).select_related("hostel"))
    ctx.update({
        "vehicles": list(m.Vehicle.objects.filter(tenant=tenant, is_deleted=False)),
        "routes": list(m.TransportRoute.objects.filter(tenant=tenant, is_deleted=False).prefetch_related("stops")),
        "allocations": list(m.TransportAllocation.objects.filter(tenant=tenant, is_deleted=False).select_related("student", "route", "vehicle")[:30]),
        "library_items": list(m.LibraryItem.objects.filter(tenant=tenant, is_deleted=False)),
        "loans": list(m.Loan.objects.filter(tenant=tenant, is_deleted=False, return_date__isnull=True).select_related("item", "student", "staff")[:30]),
        "inventory": list(m.InventoryItem.objects.filter(tenant=tenant, is_deleted=False)),
        "rooms": rooms,
        "hostels": list(m.Hostel.objects.filter(tenant=tenant, is_deleted=False)),
        "room_allocations": list(m.RoomAllocation.objects.filter(tenant=tenant, is_deleted=False, check_out__isnull=True).select_related("student", "room", "room__hostel")[:30]),
        "hostel_occupied": m.RoomAllocation.objects.filter(tenant=tenant, is_deleted=False, check_out__isnull=True).count(),
        "hostel_capacity": sum(r.capacity for r in rooms),
    })
    return render(request, "core/portal/operations.html", ctx)


def page_library(request, portal, tenant, role):
    ctx = _shell(request, portal, "library", "Library")
    items = list(m.LibraryItem.objects.filter(tenant=tenant, is_deleted=False))
    loans = m.Loan.objects.filter(tenant=tenant, is_deleted=False).select_related("item", "student", "staff")
    if portal == "student":
        stu = own_student(request, tenant)
        loans = loans.filter(student=stu) if stu else loans.none()
    ctx.update({"items": items, "loans": list(loans.order_by("-issue_date")[:30])})
    return render(request, "core/portal/library.html", ctx)


def page_hostel(request, portal, tenant, role):
    ctx = _shell(request, portal, "hostel", "Hostel & Transport")
    stu = own_student(request, tenant)
    room_alloc = m.RoomAllocation.objects.filter(tenant=tenant, student=stu, check_out__isnull=True).select_related("room", "room__hostel").first() if stu else None
    transport = m.TransportAllocation.objects.filter(tenant=tenant, student=stu).select_related("route", "vehicle").first() if stu else None
    ctx.update({"room_alloc": room_alloc, "transport": transport,
                "my_stops": list(transport.route.stops.all()) if transport else []})
    return render(request, "core/portal/hostel.html", ctx)


def page_certificates(request, portal, tenant, role):
    if request.method == "POST":
        err = _require_full(request, portal, "certificates", "certificates")
        if err:
            return err
        action = request.POST.get("action")
        if action == "issue":
            template = get_object_or_404(m.CertificateTemplate, pk=request.POST.get("template"), tenant=tenant, is_deleted=False)
            student = get_object_or_404(m.Student, pk=request.POST.get("student"), tenant=tenant, is_deleted=False)
            cert = m.IssuedCertificate.objects.create(tenant=tenant, template=template, student=student)
            m.AuditEvent.log(tenant, request.user, "certificate.issue", cert)
            messages.success(request, f"Certificate {cert.serial_number} issued to {student.full_name}.")
        elif action == "revoke":
            cert = get_object_or_404(m.IssuedCertificate, pk=request.POST.get("certificate"), tenant=tenant, is_deleted=False)
            if cert.status != "revoked":
                cert.status = "revoked"
                cert.save(update_fields=["status"])
                m.AuditEvent.log(tenant, request.user, "certificate.revoke", cert)
                messages.success(request, f"Certificate {cert.serial_number} revoked.")
        return redirect(f"/portal/{portal}/certificates/")
    ctx = _shell(request, portal, "certificates", "Certificates")
    qs = m.IssuedCertificate.objects.filter(tenant=tenant, is_deleted=False).select_related("template", "student").order_by("-issue_date", "-id")
    if portal == "student":
        stu = own_student(request, tenant)
        qs = qs.filter(student=stu) if stu else qs.none()
    elif portal == "guardian":
        qs = qs.filter(student__in=guardian_children(request, tenant))
    ctx.update({"certificates": list(qs[:60]),
                "templates": list(m.CertificateTemplate.objects.filter(tenant=tenant, is_deleted=False)),
                "students": list(m.Student.objects.filter(tenant=tenant, status="active", is_deleted=False).order_by("full_name")),
                "can_act": vis.can_use(role, "certificates")})
    return render(request, "core/portal/certificates.html", ctx)


def page_announcements(request, portal, tenant, role):
    if request.method == "POST":
        err = _require_full(request, portal, "announcements", "announcements")
        if err:
            return err
        title = request.POST.get("title", "").strip()
        body = request.POST.get("body", "").strip()
        if title and body:
            ann = m.Announcement.objects.create(tenant=tenant, title=title, body=body,
                                                audience=request.POST.get("audience", "all"))
            m.AuditEvent.log(tenant, request.user, "announcement.create", ann)
            messages.success(request, "Announcement published.")
        else:
            messages.error(request, "Title and message are both required.")
        return redirect(f"/portal/{portal}/announcements/")
    ctx = _shell(request, portal, "announcements", "Announcements")
    anns = recent_announcements(tenant, 30)
    labels = {"all": "Everyone", "students": "Students", "teachers": "Teachers", "guardians": "Guardians"}
    for ann in anns:
        ann.audience_label = labels.get((ann.audience or "all").lower(), (ann.audience or "Everyone").title())
    ctx.update({"announcements": anns,
                "events": upcoming_events(tenant),
                "can_post": vis.can_use(role, "announcements")})
    return render(request, "core/portal/announcements.html", ctx)


def page_ai(request, portal, tenant, role):
    ctx = _shell(request, portal, "ai", "AI Assistant")
    answer = None
    question = ""
    if request.method == "POST":
        question = (request.POST.get("question") or "").strip()
        if question:
            intent = _ai_classify_question(question)
            if intent == "unsupported":
                answer = ("I can only answer questions about your institution's attendance, fees, "
                          "results, at-risk students, payroll and library — please try one of the suggested questions.")
                _ai_log(tenant, request.user, role, question, intent, "unsupported", [], answer)
            else:
                allowed, reason = _ai_permission(intent, role)
                if not allowed:
                    answer = reason
                    _ai_log(tenant, request.user, role, question, intent, "denied",
                            AI_INTENT_SOURCES.get(intent, []), answer)
                else:
                    answer, _data = _ai_answer(intent, request, tenant, role, question)
                    _ai_log(tenant, request.user, role, question, intent, "answered",
                            AI_INTENT_SOURCES.get(intent, []), answer)
    suggested = [q for q in AI_SUPPORTED_QUESTIONS
                 if _ai_permission(_ai_classify_question(q), role)[0]]
    ctx.update({"answer": answer, "question": question,
                "suggested": suggested})
    return render(request, "core/portal/ai.html", ctx)


def page_profile(request, portal, tenant, role):
    ctx = _shell(request, portal, "profile", "My Profile")
    stu = own_student(request, tenant)
    ctx.update({"ident": student_identity(tenant, stu)})
    return render(request, "core/portal/profile.html", ctx)


def page_institutions(request, portal, tenant, role):
    ctx = _shell(request, portal, "institutions", "Institutions")
    rows = []
    for t in m.Tenant.objects.filter(is_deleted=False).select_related("plan").order_by("name"):
        from .subscriptions import current_subscription
        rows.append({"tenant": t, "subscription": current_subscription(t),
                     "students": m.Student.objects.filter(tenant=t, status="active").count(),
                     "staff": m.Staff.objects.filter(tenant=t).count(),
                     "fees": _fee_data(t),
                     "members": m.Membership.objects.filter(tenant=t).count()})
    ctx.update({"rows": rows, "plans": list(m.Plan.objects.all())})
    return render(request, "core/portal/institutions.html", ctx)


def page_visibility(request, portal, tenant, role):
    if request.method == "POST":
        if role != "super_head":
            return _forbidden(request, portal, "visibility")
        changed = 0
        for r in vis.EDITABLE_ROLES:
            for module in vis.MODULE_KEYS:
                level = request.POST.get(f"level_{r}_{module}")
                if level not in ("full", "view", "none"):
                    continue
                if level == vis.DEFAULT_MATRIX.get(r, {}).get(module):
                    deleted, _ = m.RoleVisibility.objects.filter(role=r, module=module).delete()
                    changed += deleted
                else:
                    _row, created = m.RoleVisibility.objects.update_or_create(
                        role=r, module=module, defaults={"level": level})
                    changed += 1
        m.AuditEvent.log(tenant, request.user, "visibility.update", None)
        messages.success(request, "Visibility updated. Menus and page access now follow the new settings.")
        return redirect(f"/portal/{portal}/visibility/")
    ctx = _shell(request, portal, "visibility", "Visibility Control")
    matrix = vis.matrix_snapshot()
    rows = []
    for module, label in vis.MODULES:
        rows.append({"module": module, "label": label,
                     "cells": [{"role": r, "level": matrix[r][module]} for r in vis.EDITABLE_ROLES]})
    ctx.update({"rows": rows, "roles": [(r, vis.ROLE_LABELS[r]) for r in vis.EDITABLE_ROLES]})
    return render(request, "core/portal/visibility.html", ctx)


def page_audit(request, portal, tenant, role):
    ctx = _shell(request, portal, "audit", "Audit Log")
    qs = m.AuditEvent.objects.select_related("tenant", "actor").order_by("-created_at")
    if portal != "super-head":
        qs = qs.filter(tenant=tenant)
    ctx.update({"events": list(qs[:100])})
    return render(request, "core/portal/audit.html", ctx)


def page_subscriptions(request, portal, tenant, role):
    """Super Head (Ali): har institution ki subscription + expiry reminders."""
    from datetime import date as _date
    from .subscriptions import (create_reminder, dispatch_reminder,
                                ensure_auto_reminders, current_subscription,
                                email_configured)
    if role != "super_head":
        return _forbidden(request, portal, "subscriptions")
    ensure_auto_reminders(actor=request.user)
    if request.method == "POST":
        action = request.POST.get("action")
        def parse_date(raw):
            try:
                y, mo, d = [int(x) for x in (raw or "").split("-")]
                return _date(y, mo, d)
            except Exception:
                return None
        if action in ("add", "edit"):
            inst = m.Tenant.objects.filter(pk=request.POST.get("institution"), is_deleted=False).first()
            start, end = parse_date(request.POST.get("start_date")), parse_date(request.POST.get("end_date"))
            try:
                amount = Decimal(request.POST.get("amount") or "0")
            except Exception:
                amount = None
            if inst is None or start is None or end is None or amount is None or end < start:
                messages.error(request, "Please choose an institution and valid dates (end date after start date).")
            else:
                if action == "edit":
                    sub = get_object_or_404(m.Subscription, pk=request.POST.get("subscription"))
                    sub.tenant = inst
                else:
                    sub = m.Subscription(tenant=inst)
                sub.plan_name = (request.POST.get("plan_name") or "Professional").strip()
                sub.start_date, sub.end_date, sub.amount = start, end, amount
                sub.contact_email = (request.POST.get("contact_email") or "").strip()
                sub.notes = (request.POST.get("notes") or "").strip()
                sub.is_deleted = False
                sub.save()
                inst.subscription_status = "active" if sub.status != "expired" else "suspended"
                inst.save(update_fields=["subscription_status"])
                m.AuditEvent.log(inst, request.user,
                                 "subscription.create" if action == "add" else "subscription.update", sub)
                messages.success(request, f"Subscription saved for {inst.name}: {sub.plan_name} till {end:%d %b %Y} ({sub.status_label}).")
        elif action == "renew":
            sub = get_object_or_404(m.Subscription, pk=request.POST.get("subscription"))
            new_end = parse_date(request.POST.get("new_end_date"))
            if new_end is None or new_end <= sub.end_date:
                messages.error(request, "Renewal needs a new end date after the current end date.")
            else:
                sub.end_date = new_end
                sub.save(update_fields=["end_date"])
                sub.tenant.subscription_status = "active"
                sub.tenant.save(update_fields=["subscription_status"])
                m.AuditEvent.log(sub.tenant, request.user, "subscription.renew", sub)
                messages.success(request, f"{sub.tenant.name} renewed till {new_end:%d %b %Y}.")
        elif action == "send-reminder":
            sub = get_object_or_404(m.Subscription, pk=request.POST.get("subscription"), is_deleted=False)
            reminder = create_reminder(sub, kind="manual", actor=request.user)
            if reminder.status == "sent":
                messages.success(request, f"Reminder email sent to {reminder.recipient} for {sub.tenant.name}.")
            else:
                messages.success(request, f"Reminder for {sub.tenant.name} is QUEUED (not sent yet): {reminder.provider_note}")
        elif action == "resend":
            reminder = get_object_or_404(m.SubscriptionReminder, pk=request.POST.get("reminder"))
            dispatch_reminder(reminder)
            m.AuditEvent.log(reminder.tenant, request.user, "subscription.reminder.resend", reminder)
            messages.success(request, f"Reminder status: {reminder.get_status_display()}. {reminder.provider_note}")
        elif action == "delete":
            sub = get_object_or_404(m.Subscription, pk=request.POST.get("subscription"), is_deleted=False)
            sub.is_deleted = True
            sub.deleted_at = timezone.now()
            sub.save(update_fields=["is_deleted", "deleted_at"])
            m.AuditEvent.log(sub.tenant, request.user, "subscription.delete", sub)
            messages.success(request, f"Subscription removed for {sub.tenant.name}.")
            return redirect(f"/portal/{portal}/subscriptions/?undo={sub.pk}")
        elif action == "undo-delete":
            sub = get_object_or_404(m.Subscription, pk=request.POST.get("subscription"))
            sub.is_deleted = False
            sub.deleted_at = None
            sub.save(update_fields=["is_deleted", "deleted_at"])
            m.AuditEvent.log(sub.tenant, request.user, "subscription.restore", sub)
            messages.success(request, f"Subscription restored for {sub.tenant.name}.")
        return redirect(f"/portal/{portal}/subscriptions/")
    undo_id = request.GET.get("undo")
    rows = []
    for t in m.Tenant.objects.filter(is_deleted=False).order_by("name"):
        rows.append({"tenant": t, "subscription": current_subscription(t),
                     "students": m.Student.objects.filter(tenant=t, status="active", is_deleted=False).count()})
    ctx = _shell(request, portal, "subscriptions", "Subscriptions")
    ctx.update({
        "rows": rows,
        "institutions": list(m.Tenant.objects.filter(is_deleted=False).order_by("name")),
        "plans": list(m.Plan.objects.all().order_by("name")),
        "reminders": list(m.SubscriptionReminder.objects.select_related("tenant", "subscription")
                          .order_by("-created_at")[:30]),
        "email_configured": email_configured(),
        "undo_id": undo_id,
        "today": timezone.localdate(),
    })
    return render(request, "core/portal/subscriptions.html", ctx)



PAGE_HANDLERS = {
    "students": page_students, "staff": page_staff, "admissions": page_admissions,
    "fees": page_fees, "invoices": page_invoices, "payments": page_payments,
    "fee-structures": page_fee_structures, "payroll": page_payroll,
    "payslip": page_payroll, "timetable": page_timetable, "results": page_results,
    "exams": page_exams, "marks": page_marks, "classes": page_classes_manage,
    "lms": page_lms, "assignments": page_assignments, "operations": page_operations,
    "library": page_library, "hostel": page_hostel, "certificates": page_certificates,
    "announcements": page_announcements, "ai": page_ai, "profile": page_profile,
    "institutions": page_institutions, "subscriptions": page_subscriptions,
    "visibility": page_visibility, "audit": page_audit,
}


@login_required
def portal_page(request, portal, slug):
    tenant, role, err = _guard(request, portal, slug)
    if err:
        return err
    if slug == "dashboard":
        return DASHBOARDS[portal](request, portal, tenant, role)
    if slug == "attendance":
        if portal == "teacher" or (request.GET.get("mark") and vis.can_use(role, "attendance")
                                   and role not in ("student", "guardian")):
            return page_mark_attendance(request, portal, tenant, role)
        return page_attendance(request, portal, tenant, role)
    handler = PAGE_HANDLERS.get(slug)
    if handler is None:
        raise Http404("Page not found")
    return handler(request, portal, tenant, role)


@login_required
def portal_course(request, portal, course_id):
    tenant, role, err = _guard(request, portal, "lms")
    if err:
        return err
    return page_course(request, portal, tenant, role, course_id)


@login_required
def change_password(request):
    tenant = get_tenant(request)
    role = get_role(request, tenant)
    portal = vis.portal_for_role(role) if role else "student"
    if request.method == "POST":
        form = PasswordChangeForm(request.user, request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            messages.success(request, "Your password has been changed.")
            return redirect(vis.portal_home_url(role))
    else:
        form = PasswordChangeForm(request.user)
    ctx = _shell(request, portal, "dashboard", "Change Password")
    ctx.update({"form": form})
    return render(request, "core/portal/change_password.html", ctx)


# ---------------- printable documents (certificate / report card / receipt) ----------------

def _amount_in_words(amount):
    """PKR amount in English words (lakh/crore aware enough for school fees)."""
    ones = ["Zero","One","Two","Three","Four","Five","Six","Seven","Eight","Nine","Ten",
            "Eleven","Twelve","Thirteen","Fourteen","Fifteen","Sixteen","Seventeen","Eighteen","Nineteen"]
    tens = ["","","Twenty","Thirty","Forty","Fifty","Sixty","Seventy","Eighty","Ninety"]
    def below1000(n):
        parts = []
        if n >= 100:
            parts.append(ones[n // 100] + " Hundred"); n %= 100
        if n >= 20:
            parts.append(tens[n // 10] + ((" " + ones[n % 10]) if n % 10 else ""))
        elif n:
            parts.append(ones[n])
        return " ".join(parts)
    n = int(Decimal(amount).quantize(Decimal("1")))
    if n == 0:
        return "Zero Rupees Only"
    parts = []
    for value, label in [(10_000_000, "Crore"), (100_000, "Lakh"), (1_000, "Thousand")]:
        if n >= value:
            parts.append(below1000(n // value) + " " + label); n %= value
    if n:
        parts.append(below1000(n))
    return " ".join(parts) + " Rupees Only"


def _staff_name(tenant, role_type):
    staff = m.Staff.objects.filter(tenant=tenant, role_type=role_type).order_by("id").first()
    return staff.full_name if staff else ""


def _doc_scope_student(request, tenant, role, student):
    """True if this role may view documents for this student."""
    if role == "student":
        own = own_student(request, tenant)
        return own is not None and own.pk == student.pk
    if role == "guardian":
        return guardian_children(request, tenant).filter(pk=student.pk).exists()
    if role == "teacher":
        return student.section_id in teacher_section_ids(request, tenant)
    return True


@login_required
def print_certificate(request, portal, cert_id):
    tenant, role, err = _guard(request, portal, "certificates")
    if err:
        return err
    cert = get_object_or_404(
        m.IssuedCertificate.objects.select_related("template", "student", "student__grade", "student__section"),
        pk=cert_id, tenant=tenant, is_deleted=False)
    if not _doc_scope_student(request, tenant, role, cert.student):
        return _forbidden(request, portal, "certificates")
    body = (cert.template.body_template or "").replace("{student_name}", cert.student.full_name) \
        .replace("{serial_number}", cert.serial_number)
    return render(request, "core/portal/print_certificate.html", {
        "tenant": tenant, "cert": cert, "student": cert.student, "body": body,
        "head_name": _staff_name(tenant, "admin"), "principal_name": _staff_name(tenant, "admin"),
        "portal": portal})


@login_required
def print_report_card(request, portal, student_id):
    tenant, role, err = _guard(request, portal, "results")
    if err:
        return err
    student = get_object_or_404(
        m.Student.objects.select_related("grade", "section", "section__grade"),
        pk=student_id, tenant=tenant, is_deleted=False)
    if not _doc_scope_student(request, tenant, role, student):
        return _forbidden(request, portal, "results")
    results = m.StudentResult.objects.filter(tenant=tenant, student=student).select_related("exam")
    if role in ("student", "guardian"):
        results = results.filter(status="published")
    result = results.order_by("-exam_id", "-id").first()
    guardian_link = m.GuardianStudentLink.objects.filter(tenant=tenant, student=student) \
        .select_related("guardian").order_by("id").first()
    year = m.AcademicYear.objects.filter(tenant=tenant, is_current=True).first()
    remarks = "Promoted to the next class. Keep up the good work." if (result and result.passed) \
        else "Needs improvement. Please meet the class in-charge to discuss a support plan."
    return render(request, "core/portal/print_report_card.html", {
        "tenant": tenant, "student": student, "result": result,
        "guardian_name": guardian_link.guardian.full_name if guardian_link else "",
        "session": year.name if year else "",
        "remarks": remarks,
        "class_incharge": _staff_name(tenant, "teacher"),
        "principal_name": _staff_name(tenant, "admin"),
        "portal": portal})


@login_required
def print_receipt(request, portal, payment_id):
    slug = "invoices" if portal == "accountant" else "fees"
    tenant, role, err = _guard(request, portal, slug)
    if err:
        return err
    payment = get_object_or_404(
        m.Payment.objects.select_related("invoice", "invoice__student", "invoice__student__grade",
                                         "invoice__student__section", "receipt")
        .prefetch_related("invoice__lines"),
        pk=payment_id, tenant=tenant, is_deleted=False)
    student = payment.invoice.student
    if not _doc_scope_student(request, tenant, role, student):
        return _forbidden(request, portal, slug)
    remaining = payment.amount
    rows = []
    for line in payment.invoice.lines.all():
        paid_here = min(line.amount, remaining) if remaining > 0 else Decimal("0.00")
        remaining -= paid_here
        rows.append({"description": line.description, "due": line.amount,
                     "concession": Decimal("0.00"), "paid": paid_here})
    year = m.AcademicYear.objects.filter(tenant=tenant, is_current=True).first()
    return render(request, "core/portal/print_receipt.html", {
        "tenant": tenant, "payment": payment, "invoice": payment.invoice,
        "student": student, "rows": rows, "session": year.name if year else "",
        "amount_words": _amount_in_words(payment.amount), "portal": portal})
