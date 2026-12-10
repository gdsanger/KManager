// Lead-Detail: Bei Wechsel auf "Verloren" Modal mit Pflichtfeld Verlustgrund öffnen.
document.addEventListener('DOMContentLoaded', function () {
    var modalElement = document.getElementById('verlustModal');
    if (!modalElement) {
        return;
    }
    var modal = bootstrap.Modal.getOrCreateInstance(modalElement);

    // Das Select wird beim HTMX-Swap ersetzt, daher Event-Delegation.
    document.addEventListener('change', function (event) {
        var select = event.target;
        if (select.id === 'lead-status-select' && select.value === 'VERLOREN') {
            select.value = select.dataset.aktuell;
            modal.show();
        }
    });

    document.body.addEventListener('htmx:afterRequest', function (event) {
        if (event.detail.elt && event.detail.elt.id === 'verlust-form' && event.detail.successful) {
            modal.hide();
        }
    });
});
