from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0007_phase7_integrations_mobile"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.AlterField(
            model_name="membership",
            name="role",
            field=models.CharField(choices=[("super_head", "Super Head"), ("director", "Director"), ("owner", "Owner"), ("admin", "Admin"), ("principal", "Principal"), ("accountant", "Accountant"), ("teacher", "Teacher"), ("student", "Student"), ("guardian", "Guardian")], max_length=20),
        ),
        migrations.AddField(
            model_name="guardian",
            name="user",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="guardian_records", to=settings.AUTH_USER_MODEL),
        ),
        migrations.CreateModel(
            name="RoleVisibility",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("role", models.CharField(choices=[("super_head", "Super Head"), ("director", "Director"), ("owner", "Owner"), ("admin", "Admin"), ("principal", "Principal"), ("accountant", "Accountant"), ("teacher", "Teacher"), ("student", "Student"), ("guardian", "Guardian")], max_length=20)),
                ("module", models.CharField(max_length=40)),
                ("level", models.CharField(choices=[("full", "Full use"), ("view", "View only"), ("none", "Not visible")], default="none", max_length=8)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"ordering": ["role", "module"], "unique_together": {("role", "module")}},
        ),
    ]
