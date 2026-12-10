/*
 * CRM-Dashboard: horizontaler Sales Funnel (Balkenlänge = Anzahl offener Leads).
 *
 * Die Daten kommen über ein <script type="application/json">-Element aus dem
 * Template (json_script). Ein Klick auf einen Balken öffnet die Lead-Liste,
 * gefiltert auf den Status (URLs liefert der Server). Die gleichen Werte stehen
 * zusätzlich als Tabelle unter dem Diagramm; neben der Farbe unterscheiden die
 * Statusbeschriftungen an der Achse die Balken.
 */
(function () {
    'use strict';

    const dataElement = document.getElementById('crm-funnel-data');
    const canvas = document.getElementById('crm-funnel-chart');
    if (!dataElement || !canvas || typeof Chart === 'undefined') {
        return;
    }

    const data = JSON.parse(dataElement.textContent);

    const BAR_COLOR = '#3987e5';
    const TEXT_COLOR = '#cbd5e1';
    const GRID_COLOR = 'rgba(203, 213, 225, 0.15)';

    const currency = new Intl.NumberFormat('de-DE', {style: 'currency', currency: 'EUR'});

    new Chart(canvas, {
        type: 'bar',
        data: {
            labels: data.labels,
            datasets: [{
                label: 'Offene Leads',
                data: data.anzahl,
                backgroundColor: BAR_COLOR,
                borderColor: BAR_COLOR,
                borderWidth: 1,
            }],
        },
        options: {
            indexAxis: 'y',
            responsive: true,
            maintainAspectRatio: false,
            onClick: function (event, elements) {
                if (elements.length) {
                    window.location.href = data.urls[elements[0].index];
                }
            },
            onHover: function (event, elements) {
                event.native.target.style.cursor = elements.length ? 'pointer' : 'default';
            },
            plugins: {
                legend: {display: false},
                tooltip: {
                    callbacks: {
                        label: function (context) {
                            const i = context.dataIndex;
                            return [
                                'Anzahl: ' + data.anzahl[i],
                                'Volumen: ' + currency.format(Number(data.volumen[i])),
                                'Gewichtet: ' + currency.format(Number(data.gewichtet[i])),
                            ];
                        },
                    },
                },
            },
            scales: {
                x: {
                    beginAtZero: true,
                    ticks: {color: TEXT_COLOR, precision: 0},
                    grid: {color: GRID_COLOR},
                },
                y: {
                    ticks: {color: TEXT_COLOR},
                    grid: {display: false},
                },
            },
        },
    });
})();
