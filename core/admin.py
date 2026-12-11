from django.contrib import admin
from . import models as m
for model in [m.Plan,m.Tenant,m.Membership,m.Campus,m.AcademicYear,m.GradeLevel,m.Section,m.Subject,m.Staff,m.Student,m.Guardian,m.GuardianStudentLink,m.AdmissionApplication,m.AttendanceSession,m.AttendanceRecord,m.FeeStructure,m.FeeItem,m.Invoice,m.InvoiceLine,m.Payment,m.Receipt,m.Announcement,m.AuditEvent]:
    admin.site.register(model)
