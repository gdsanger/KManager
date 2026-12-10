// Lead-Dokumente: Drag-and-drop auf die Dropzone übernimmt die Dateien ins Dateifeld.
// Delegiert am document, damit die Zone auch nach HTMX-Austausch des Bereichs funktioniert.
(function () {
    function zone(event) {
        return event.target.closest ? event.target.closest('[data-dropzone]') : null;
    }

    ['dragenter', 'dragover'].forEach(function (name) {
        document.addEventListener(name, function (event) {
            var z = zone(event);
            if (z) {
                event.preventDefault();
                z.classList.add('dokument-dropzone-aktiv');
            }
        });
    });

    document.addEventListener('dragleave', function (event) {
        var z = zone(event);
        if (z && !z.contains(event.relatedTarget)) {
            z.classList.remove('dokument-dropzone-aktiv');
        }
    });

    document.addEventListener('drop', function (event) {
        var z = zone(event);
        if (!z) {
            return;
        }
        event.preventDefault();
        z.classList.remove('dokument-dropzone-aktiv');
        var input = z.querySelector('input[type="file"]');
        if (input && event.dataTransfer && event.dataTransfer.files.length) {
            input.files = event.dataTransfer.files;
        }
    });
})();
