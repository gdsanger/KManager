from django.db import migrations

EXPORTABLE_STATUSES = ('APPROVED', 'PAID')


def _resolve(cost_type_sub, cost_type_main):
    """Aufwandskonto nach der Regel aus finanzen.services.accounts (Stand der Migration)."""
    chain = []
    if cost_type_sub is not None:
        chain.append(cost_type_sub)
    main = cost_type_main
    if main is None and cost_type_sub is not None:
        main = cost_type_sub.parent
    if main is not None:
        chain.append(main)
    for ct in chain:
        account = (ct.aufwandskonto or '').strip()
        if account:
            return account
    return ''


def backfill(apps, schema_editor):
    InvoiceIn = apps.get_model('lieferantenwesen', 'InvoiceIn')
    InvoiceInLine = apps.get_model('lieferantenwesen', 'InvoiceInLine')
    for invoice in InvoiceIn.objects.filter(status__in=EXPORTABLE_STATUSES):
        lines = list(InvoiceInLine.objects.filter(invoice=invoice))
        if not lines:
            if not invoice.expense_account:
                account = _resolve(invoice.cost_type_sub, invoice.cost_type_main)
                if account:
                    invoice.expense_account = account
                    invoice.save(update_fields=['expense_account'])
            continue
        for line in lines:
            if line.expense_account:
                continue
            if line.cost_type_sub_line_id or line.cost_type_main_line_id:
                account = _resolve(line.cost_type_sub_line, line.cost_type_main_line)
            else:
                account = _resolve(invoice.cost_type_sub, invoice.cost_type_main)
            if account:
                line.expense_account = account
                line.save(update_fields=['expense_account'])


class Migration(migrations.Migration):

    dependencies = [
        ('lieferantenwesen', '0010_invoicein_expense_account_snapshot'),
    ]

    operations = [
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
