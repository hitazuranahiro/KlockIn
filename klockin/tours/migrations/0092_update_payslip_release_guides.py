"""Explain release status in the original payroll guides."""

from django.db import migrations


UPDATES = (
    (
        "payslip-tour",
        3,
        "Payslip Status",
        "Each payslip has a status: Draft (created but not yet reviewed), Review Ongoing (sent for employee review), Confirmed (approved and ready to pay) and Paid (salary has been disbursed). Use the inline status dropdown on each row to update the status directly from the list.",
        "Payslips start as Draft and may go through internal review. Employees can view their own payslips once they are Confirmed or Paid. Use the status control to update an individual payslip.",
    ),
    (
        "payslip-tour",
        6,
        "Send for Review & Confirm",
        "Once payslips are generated, send them to employees for review. After the review period, confirm the payslips to lock the figures. Confirmed payslips can then be marked as Paid once the salary transfer is complete.",
        "Review draft payslips within payroll before confirming them. Confirmation makes a payslip available to its employee. Mark it Paid once the salary transfer is complete.",
    ),
    (
        "payslip-tour",
        7,
        "Send via Mail & Export",
        "Use Actions → Send Via Mail to email payslips directly to employees. Use Actions → Export or Payslip Report to download payslip data as a spreadsheet for finance or audit purposes.",
        "Use Actions → Send Via Mail to email selected Confirmed or Paid payslips. Use Actions → Export or Payslip Report to download spreadsheets for finance or audit work.",
    ),
    (
        "individual-payslip-tour",
        4,
        "Send via Mail",
        "Click the mail icon to email this payslip directly to the employee. Once sent, the icon turns green to confirm delivery. Employees can then view their payslip from their self-service portal.",
        "After confirmation, the employee can view this payslip in self-service. Use the mail icon to send a Confirmed or Paid payslip by email.",
    ),
)


def update_guides(apps, schema_editor, *, reverse=False):
    steps = apps.get_model("horilla_tour", "TourStep").objects.using(
        schema_editor.connection.alias
    )
    for slug, sequence, title, old, new in UPDATES:
        current, replacement = (new, old) if reverse else (old, new)
        steps.filter(
            tour__slug=slug,
            tour__company_id__isnull=True,
            tour__modified_by__isnull=True,
            modified_by__isnull=True,
            sequence=sequence,
            title=title,
            description=current,
        ).update(description=replacement)


def restore_guides(apps, schema_editor):
    update_guides(apps, schema_editor, reverse=True)


class Migration(migrations.Migration):
    dependencies = [("horilla_tour", "0091_klockin_table_names")]
    operations = [migrations.RunPython(update_guides, restore_guides)]
