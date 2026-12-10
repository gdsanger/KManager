// Lead-Formular: Wahrscheinlichkeit pro Status vorschlagen, Verlustgrund nur bei "Verloren".
document.addEventListener('DOMContentLoaded', function () {
    var daten = document.getElementById('status-wahrscheinlichkeit');
    var status = document.getElementById('id_status');
    var wahrscheinlichkeit = document.getElementById('id_wahrscheinlichkeit');
    var verlustgrund = document.getElementById('verlustgrund-gruppe');
    if (!daten || !status) {
        return;
    }
    var vorschlaege = JSON.parse(daten.textContent);

    function verlustgrundUmschalten() {
        if (verlustgrund) {
            verlustgrund.classList.toggle('d-none', status.value !== 'VERLOREN');
        }
    }

    status.addEventListener('change', function () {
        if (wahrscheinlichkeit && Object.prototype.hasOwnProperty.call(vorschlaege, status.value)) {
            wahrscheinlichkeit.value = vorschlaege[status.value];
        }
        verlustgrundUmschalten();
    });
    verlustgrundUmschalten();
});
