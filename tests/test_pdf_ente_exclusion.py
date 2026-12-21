"""Regressione: l'esclusione per requisito ente è già motivata dalla causale scelta."""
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
        assert preview["riepilogo"]["regolare"] == 2, preview["schede"]
        assert preview["riepilogo"]["da_verificare"] == 1, preview["schede"]

        by_esito = {item["esito"]: item for item in preview["schede"]}
        for _, _, status in cases[:2]:
            item = by_esito[status]
            assert item["stato"] == "regolare"
            assert item["decisione"] == "escluso"
            assert item["note"] == ""
            assert item["punteggio"] is None
            # I dettagli interni dei punteggi non vengono esposti nell'anteprima.

        general = by_esito[cases[2][2]]
        assert general["stato"] == "da_verificare"
        assert general["decisione"] == "escluso"
        assert "Motivazione" in general["motivo"]

        confirmed = _confirm(client, preview["token"])
        assert confirmed["acquisite"] == 2
        assert confirmed["da_verificare"] == 1

        with server.connect() as db:
            rows = db.execute(
                "SELECT esito, stato, decisione, totale_calcolato, note "
                "FROM valutazioni_pdf"
            ).fetchall()
        stored = {row["esito"]: row for row in rows}
        for _, _, status in cases[:2]:
            row = stored[status]
            assert row["stato"] == "Acquisita"
            assert row["decisione"] == "escluso"
            assert row["totale_calcolato"] is None
            assert row["note"] == ""

        # Le schede non acquisite conservano il PDF, ma non registrano l'esito
        # come decisione acquisita: il campo esito resta vuoto e la decisione è da verificare.
        row = stored[""]
        assert row["stato"] == "Da verificare"
        assert row["decisione"] == "da_verificare"
        assert row["totale_calcolato"] is None
        assert row["note"] == ""
