"""Regressione delle causali autosufficienti e recupero dei PDF già archiviati.

I documenti e le candidature sono sintetici: nessun dato di candidati reali.
"""
from test_pdf_import import _setup, _edit, _preview, _confirm


CAUSE = (
    "CANDIDATO NON AMMISSIBILE - REQUISITO ENTE NON SODDISFATTO",
    "CANDIDATO NON AMMISSIBILE - REQUISITI GENERALI NON SODDISFATTI",
)


def test_archived_exclusions_are_revalidated_from_integral_originals(tmp_path, monkeypatch):
    server, client, sheets = _setup(tmp_path, monkeypatch)
    docs = list(sheets.values())[:2]
    pdfs = [(f"origine_{n}.pdf", _edit(pdf, {"STATUS": cause}))
            for n, (pdf, cause) in enumerate(zip(docs, CAUSE))]
    with client:
        preview = _preview(client, pdfs)
        assert preview["riepilogo"]["regolare"] == 2, preview["schede"]
        assert _confirm(client, preview["token"])["acquisite"] == 2

        with server.connect() as db:
            originals = db.execute("""
                SELECT id,sha256,percorso,esito FROM valutazioni_pdf ORDER BY id
            """).fetchall()
            assert len(originals) == 2
            # Ricostruzione del vecchio stato registrato prima della correzione.
            for row in originals:
                db.execute("""
                    UPDATE valutazioni_pdf
                    SET stato='Da verificare',attiva=0,versione=0,
                        decisione='da_verificare',esito='',note='',
                        motivo='Motivazione della non idoneità o esclusione obbligatoria'
                    WHERE id=?
                """, (row["id"],))
            db.commit()

        server._rivalida_esclusioni_archiviate()
        with server.connect() as db:
            recovered = db.execute("""
                SELECT id,sha256,percorso,stato,attiva,versione,esito,
                       note,decisione,totale_calcolato
                FROM valutazioni_pdf ORDER BY id
            """).fetchall()
            assert len(recovered) == 2
            for before, after in zip(originals, recovered):
                assert after["sha256"] == before["sha256"]
                assert after["percorso"] == before["percorso"]
                assert after["stato"] == "Acquisita" and after["attiva"] == 1
                assert after["versione"] == 1
                assert after["esito"] == before["esito"]
                assert after["decisione"] == "escluso"
                assert after["totale_calcolato"] is None
                assert after["note"] == ""
                assert (tmp_path / after["percorso"]).is_file()
            events = db.execute("""
                SELECT azione FROM valutazioni_pdf_eventi
                ORDER BY id
            """).fetchall()
            assert len(events) == 2
            assert all("Rivalidazione esclusione" in e["azione"] for e in events)
            # Il riesame periodico non deve più riportarli Da verificare.
            server._refresh_application_data(db)
            assert db.execute("""
                SELECT COUNT(*) FROM valutazioni_pdf
                WHERE stato='Acquisita' AND attiva=1
            """).fetchone()[0] == 2

        server._rivalida_esclusioni_archiviate()
        with server.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM valutazioni_pdf_eventi").fetchone()[0] == 2


def test_archived_pdf_without_matching_hash_must_remain_pending(tmp_path, monkeypatch):
    server, client, sheets = _setup(tmp_path, monkeypatch)
    valid = _edit(list(sheets.values())[0], {"STATUS": CAUSE[1]})
    with client:
        preview = _preview(client, [("origine.pdf", valid)])
        assert _confirm(client, preview["token"])["acquisite"] == 1
        with server.connect() as db:
            db.execute("""
                UPDATE valutazioni_pdf
                SET stato='Da verificare',attiva=0,versione=0,
                    esito='',decisione='da_verificare',
                    motivo='Motivazione della non idoneità o esclusione obbligatoria',
                    sha256=?
            """, ("0" * 64,))
            db.commit()
        server._rivalida_esclusioni_archiviate()
        with server.connect() as db:
            row = db.execute("SELECT stato,attiva FROM valutazioni_pdf").fetchone()
            assert row["stato"] == "Da verificare" and row["attiva"] == 0
            assert db.execute("SELECT COUNT(*) FROM valutazioni_pdf_eventi").fetchone()[0] == 0


def test_manual_proposal_accepts_causale_without_another_note(tmp_path, monkeypatch):
    server, _, _ = _setup(tmp_path, monkeypatch)
    for cause in CAUSE:
        data = server.ValutazioneManuale(
            candidatura_id=1, esito=cause, punteggio=None,
            nota_commissione="",
            motivazione_tecnica="Controllo del PDF originale archiviato.",
            documento_verificato=True,
        )
        score, decision = server._convalida_dati_proposta(data)
        assert score is None and decision == "escluso"

    negative = server.ValutazioneManuale(
        candidatura_id=1,
        esito="CANDIDATO NON IDONEO - PROFILO PROFESSIONALE NON COERENTE",
        punteggio=None, nota_commissione="",
        motivazione_tecnica="Controllo del PDF originale archiviato.",
        documento_verificato=True,
    )
    from fastapi import HTTPException
    try:
        server._convalida_dati_proposta(negative)
    except HTTPException as error:
        assert error.status_code == 400
    else:
        raise AssertionError("Un esito non idoneo privo di motivazione deve essere respinto")
