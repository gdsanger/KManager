// Lead-Detail: Aufruf mit Anker (z. B. #wiedervorlagen) öffnet direkt den passenden Tab.
document.addEventListener('DOMContentLoaded', function () {
    function tabAusAnker() {
        var name = window.location.hash.replace('#', '');
        if (!name) {
            return;
        }
        var button = document.getElementById('tab-' + name);
        if (button) {
            bootstrap.Tab.getOrCreateInstance(button).show();
        }
    }

    tabAusAnker();
    window.addEventListener('hashchange', tabAusAnker);
});
