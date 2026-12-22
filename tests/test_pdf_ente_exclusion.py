"""Regressione: entrambe le esclusioni per requisito sono motivazioni complete."""
from test_pdf_import import _setup, _edit, _preview, _confirm


def test_ente_requirement_exclusion_needs_no_duplicate_note(tmp_path, monkeypatch):
    server, client, sheets = _setup(tmp_path, monkeypatch)
    documents = list(sheets.values())
    assert len(documents) == 3

    cases = [
        ("ente_corrente.pdf", documents[0],
         "CANDIDATO NON AMMISSIBILE - REQUISITO ENTE NON SODDISFATTO"),
        ("ente_storico.pdf", documents[1],
         "CANDIDATO CON REQUISITO ENTE DI APPARTENENZA MANCANTE"),
        ("requisiti_generali.pdf", documents[2],
         "CANDIDATO NON AMMISSIBILE - REQUISITI GENERALI NON SODDISFATTI"),
    ]
    pdfs = [
        (filename, _edit(document, {"STATUS": status}))
        for filename, document, status in cases
    ]

    with client:
        preview = _preview(client, pdfs)
        assert preview["riepilogo"]["regolare"] == 3, preview["schede"]
        assert preview["riepilogo"]["da_verificare"] == 0, preview["schede"]

        by_esito = {item["esito"]: item for item in preview["schede"]}
        for _, _, status in cases:
            item = by_esito[status]
            assert item["stato"] == "regolare"
            assert item["decisione"] == "escluso"
            assert item["note"] == ""
            assert item["punteggio"] is None
            # I dettagli interni dei punteggi non vengono esposti nell'anteprima.

        confirmed = _confirm(client, preview["token"])
        assert confirmed["acquisite"] == 3
        assert confirmed["da_verificare"] == 0

        with server.connect() as db:
            rows = db.execute(
                "SELECT esito, stato, decisione, totale_calcolato, note "
                "FROM valutazioni_pdf"
            ).fetchall()
        stored = {row["esito"]: row for row in rows}
        for _, _, status in cases:
            row = stored[status]
            assert row["stato"] == "Acquisita"
            assert row["decisione"] == "escluso"
            assert row["totale_calcolato"] is None
            assert row["note"] == ""

        graduatoria = client.get("/api/bandi/26-02/verbali/graduatorie")
        assert graduatoria.status_code == 200
        details = graduatoria.json()["graduatorie"][0]
        assert details["schede_validate"] == 3
        assert details["schede_da_risolvere"] == 0
        assert details["verbale_generabile"]
        for job in details["incarichi"]:
            for candidate in job["candidature"]:
                if candidate["decisione"] == "escluso":
                    assert candidate["motivazione_visibile"] == candidate["esito"]
