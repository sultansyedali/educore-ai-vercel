"""Role visibility matrix + portal structure for EduCore AI.

The Super Head controls which role sees which module. Code defaults below
come from the approved redesign plan (13 Dec 2026); RoleVisibility rows in
the database override them. Level: "full" (use), "view" (read-only),
"none" (not visible at all — menu absent, page blocked, API denied).
"""
from . import models as m

MODULES = [
    ("institutions", "Institutions & Subscriptions"),
    ("visibility", "Visibility Control"),
    ("dashboard", "Dashboard"),
    ("students", "Students & Guardians"),
    ("admissions", "Admissions"),
    ("attendance", "Attendance"),
    ("fees", "Fees & Invoices"),
    ("payroll", "Payroll & Payslips"),
    ("timetable", "Timetable"),
    ("exams", "Exams & Results"),
    ("lms", "LMS & Assignments"),
    ("operations", "Transport, Library, Hostel & Inventory"),
    ("certificates", "Certificates"),
    ("announcements", "Announcements & Notifications"),
    ("ai", "AI Assistant"),
    ("audit", "Audit Log"),
]
MODULE_KEYS = [k for k, _ in MODULES]
MODULE_LABELS = dict(MODULES)

F, V, N = "full", "view", "none"

# Default matrix. Roles (Ali, 27 Dec 2026): Super Head (Ali), Admin
# (Owner/Principal/Admin ek hi), Accountant, Teacher, Student, Guardian.
# Director role khatam kar diya gaya hai.
DEFAULT_MATRIX = {
    "super_head": {k: F for k in MODULE_KEYS},
    # Admin = Owner + Principal + Admin, ek hi banda (Ali, 27 Dec 2026):
    # institution ke sab modules full. Platform modules (institutions,
    # visibility) sirf Super Head ke paas.
    "admin": {
        "institutions": N, "visibility": N, "dashboard": F, "students": F,
        "admissions": F, "attendance": F, "fees": F, "payroll": F,
        "timetable": F, "exams": F, "lms": F, "operations": F,
        "certificates": F, "announcements": F, "ai": F, "audit": F,
    },
    "accountant": {
        "institutions": N, "visibility": N, "dashboard": F, "students": V,
        "admissions": N, "attendance": N, "fees": F, "payroll": F,
        "timetable": N, "exams": N, "lms": N, "operations": N,
        "certificates": N, "announcements": V, "ai": F, "audit": N,
    },
    "teacher": {
        "institutions": N, "visibility": N, "dashboard": F, "students": V,
        "admissions": N, "attendance": F, "fees": N, "payroll": V,
        "timetable": V, "exams": F, "lms": F, "operations": V,
        "certificates": N, "announcements": F, "ai": F, "audit": N,
    },
    "student": {
        "institutions": N, "visibility": N, "dashboard": F, "students": V,
        "admissions": N, "attendance": V, "fees": V, "payroll": N,
        "timetable": V, "exams": V, "lms": F, "operations": V,
        "certificates": V, "announcements": V, "ai": F, "audit": N,
    },
    "guardian": {
        "institutions": N, "visibility": N, "dashboard": F, "students": V,
        "admissions": N, "attendance": V, "fees": V, "payroll": N,
        "timetable": V, "exams": V, "lms": N, "operations": N,
        "certificates": V, "announcements": V, "ai": N, "audit": N,
    },
}

# Roles the Super Head can edit in the matrix editor (Super Head is always full).
EDITABLE_ROLES = ["admin", "accountant", "teacher", "student", "guardian"]
ROLE_LABELS = dict(m.ROLES)

# Which portal each role lands in.
ROLE_PORTAL = {
    "super_head": "super-head",
    "admin": "admin",
    "accountant": "accountant",
    "teacher": "teacher",
    "student": "student",
    "guardian": "guardian",
}
PORTAL_TITLES = {
    "super-head": "Super Head Portal",
    "admin": "Admin Portal",
    "accountant": "Accountant Portal",
    "teacher": "Teacher Portal",
    "student": "Student Portal",
    "guardian": "Guardian Portal",
}

# Pages per portal: (slug, label, module, monogram)
PORTAL_PAGES = {
    "super-head": [
        ("dashboard", "Dashboard", "dashboard", "DB"),
        ("institutions", "Institutions", "institutions", "IN"),
        ("subscriptions", "Subscriptions", "institutions", "SB"),
        ("visibility", "Visibility Control", "visibility", "VC"),
        ("announcements", "Announcements", "announcements", "AN"),
        ("ai", "AI Assistant", "ai", "AI"),
        ("audit", "Audit Log", "audit", "AU"),
    ],
    "admin": [
        ("dashboard", "Dashboard", "dashboard", "DB"),
        ("students", "Students", "students", "ST"),
        ("admissions", "Admissions", "admissions", "AD"),
        ("attendance", "Attendance", "attendance", "AT"),
        ("fees", "Fees & Finance", "fees", "FE"),
        ("payroll", "Payroll", "payroll", "PY"),
        ("timetable", "Time Table", "timetable", "TT"),
        ("exams", "Exams & Results", "exams", "RE"),
        ("lms", "LMS", "lms", "LM"),
        ("operations", "Operations", "operations", "OP"),
        ("certificates", "Certificates", "certificates", "CE"),
        ("staff", "Staff", "students", "SF"),
        ("classes", "Classes & Subjects", "students", "CL"),
        ("announcements", "Announcements", "announcements", "AN"),
        ("ai", "AI Assistant", "ai", "AI"),
        ("audit", "Audit Log", "audit", "AU"),
    ],
    "accountant": [
        ("dashboard", "Dashboard", "dashboard", "DB"),
        ("invoices", "Invoices", "fees", "IN"),
        ("payments", "Payments & Receipts", "fees", "PA"),
        ("fee-structures", "Fee Structures", "fees", "FS"),
        ("payroll", "Payroll & Payslips", "payroll", "PY"),
        ("students", "Students (Fee View)", "students", "ST"),
        ("announcements", "Announcements", "announcements", "AN"),
        ("ai", "AI Assistant", "ai", "AI"),
    ],
    "teacher": [
        ("dashboard", "Dashboard", "dashboard", "DB"),
        ("classes", "My Classes", "students", "MC"),
        ("attendance", "Mark Attendance", "attendance", "AT"),
        ("marks", "Marks Entry", "exams", "MK"),
        ("results", "Class Results", "exams", "RE"),
        ("lms", "LMS", "lms", "LM"),
        ("assignments", "Assignments & Grading", "lms", "AS"),
        ("timetable", "My Timetable", "timetable", "TT"),
        ("library", "Library", "operations", "LI"),
        ("payslip", "My Payslip", "payroll", "PY"),
        ("announcements", "Announcements", "announcements", "AN"),
        ("ai", "AI Assistant", "ai", "AI"),
    ],
    "student": [
        ("dashboard", "Dashboard", "dashboard", "DB"),
        ("profile", "My Profile", "students", "PR"),
        ("attendance", "Attendance", "attendance", "AT"),
        ("results", "Results & Exams", "exams", "RE"),
        ("timetable", "Time Table", "timetable", "TT"),
        ("fees", "Fees & Invoices", "fees", "FE"),
        ("lms", "LMS", "lms", "LM"),
        ("assignments", "Assignments", "lms", "AS"),
        ("library", "Library", "operations", "LI"),
        ("hostel", "Hostel & Transport", "operations", "HO"),
        ("certificates", "Certificates", "certificates", "CE"),
        ("announcements", "Notifications", "announcements", "AN"),
        ("ai", "AI Assistant", "ai", "AI"),
    ],
    "guardian": [
        ("dashboard", "Dashboard", "dashboard", "DB"),
        ("attendance", "Attendance", "attendance", "AT"),
        ("results", "Results & Exams", "exams", "RE"),
        ("timetable", "Time Table", "timetable", "TT"),
        ("fees", "Fees & Invoices", "fees", "FE"),
        ("certificates", "Certificates", "certificates", "CE"),
        ("announcements", "Notifications", "announcements", "AN"),
    ],
}


def normalize_role(role):
    """Purani DB ke owner/principal/director roles ab Admin hain."""
    return m.LEGACY_ROLE_MAP.get(role, role)


def level_for(role, module):
    """Effective visibility level for a role+module (DB override wins)."""
    role = normalize_role(role)
    if role == "super_head":
        return F
    row = m.RoleVisibility.objects.filter(role=role, module=module).first()
    if row is not None:
        return row.level
    return DEFAULT_MATRIX.get(role, {}).get(module, N)


def can_see(role, module):
    return level_for(role, module) != N


def can_use(role, module):
    return level_for(role, module) == F


def portal_for_role(role):
    return ROLE_PORTAL.get(normalize_role(role), "student")


def portal_home_url(role):
    return f"/portal/{portal_for_role(role)}/dashboard/"


def page_module(portal, slug):
    for s, _label, module, _mono in PORTAL_PAGES.get(portal, []):
        if s == slug:
            return module
    return None


def menu_for(role, portal):
    """Sidebar/app-grid entries: only pages the role is allowed to see."""
    items = []
    for slug, label, module, mono in PORTAL_PAGES.get(portal, []):
        if can_see(role, module):
            items.append({
                "slug": slug, "label": label, "module": module, "mono": mono,
                "url": f"/portal/{portal}/{slug}/",
            })
    return items


def matrix_snapshot():
    """Full effective matrix for the Super Head editor."""
    return {
        role: {module: level_for(role, module) for module in MODULE_KEYS}
        for role in EDITABLE_ROLES
    }
