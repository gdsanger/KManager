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

// Kunde übernehmen: Modal nach dem ersten Laden des Inhalts öffnen.
document.addEventListener('htmx:afterSwap', function (event) {
    var ziel = event.detail.target;
    var modalElement = document.getElementById('kunde-modal');
    if (ziel && ziel.id === 'kunde-modal-content' && modalElement) {
        bootstrap.Modal.getOrCreateInstance(modalElement).show();
    }
});
