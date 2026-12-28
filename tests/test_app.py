import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import pipeline, scheduler, sources, tailor  # noqa: E402
from app.config import Paths, Settings, resource_dir  # noqa: E402
from app.db import DB  # noqa: E402
from app.latex import find_pdflatex  # noqa: E402
from app.matching import Vocabulary, required_german_rank, score_job  # noqa: E402

PROFILE = json.loads((resource_dir() / "profile.json").read_text(encoding="utf-8"))
VOCAB = Vocabulary(PROFILE)

LABEL = "Salesforce"
DATA_JOB = {"title": "Werkstudent Data Science (m/w/d)", "company": "Acme & Sons GmbH", "location": "Kassel",
            "distance_km": 40, "id": "ba:10001-1-S", "url": "http://x",
            "description": "SQL, Python, Databricks und Azure. ETL pipelines, Datenanalyse. Wir suchen eine Studentin. "
                           "Erste Erfahrung mit Salesforce von Vorteil."}


class GermanRank(unittest.TestCase):
    def test_levels(self):
        self.assertEqual(required_german_rank("Sehr gute Deutsch- und gute Englischkenntnisse"), 4)
        self.assertEqual(required_german_rank("gute Deutschkenntnisse"), 3)
        self.assertEqual(required_german_rank("Grundkenntnisse in Deutsch"), 2)
        self.assertEqual(required_german_rank("fluent German is required"), 4)
        self.assertEqual(required_german_rank("Arbeiten bei der Deutschen Bahn in Deutschland"), 0)
        self.assertEqual(required_german_rank("Python and SQL"), 0)


class Scoring(unittest.TestCase):
    def test_strong_job_scores_high(self):
        r = score_job(DATA_JOB, VOCAB)
        self.assertGreaterEqual(r.percent, 65)
        self.assertIn("Python", r.matched_skills)
        self.assertIn("salesforce", r.gaps)
        self.assertEqual(r.cluster, "data")

    def test_very_good_german_caps_score(self):
        job = dict(DATA_JOB, description=DATA_JOB["description"] + " Sehr gute Deutschkenntnisse erforderlich.")
        self.assertLessEqual(score_job(job, VOCAB).percent, 45)

    def test_degree_required_is_not_a_student_job(self):
        job = {"title": "Data Analyst", "description": "Abgeschlossenes Studium und Python, SQL, Azure.", "distance_km": 10}
        self.assertLessEqual(score_job(job, VOCAB).percent, 30)

    def test_no_skill_overlap_is_capped_even_with_data_in_title(self):
        job = {"title": "Werkstudent (m/w/d) Datenerfassung", "description": "Dateneingabe und Ablage.", "distance_km": 20}
        self.assertLessEqual(score_job(job, VOCAB).percent, 35)

    def test_fabric_is_a_skill_not_a_gap(self):
        r = score_job(dict(DATA_JOB, description=DATA_JOB["description"] + " Erfahrung mit Microsoft Fabric."), VOCAB)
        self.assertIn("Microsoft Fabric", r.matched_skills)
        self.assertNotIn("fabric", r.gaps)

    def test_german_cap_keeps_relative_order(self):
        strong = dict(DATA_JOB, description=DATA_JOB["description"] + " Sehr gute Deutschkenntnisse.")
        weak = dict(DATA_JOB, description="Python. Sehr gute Deutschkenntnisse.")
        a, b = score_job(strong, VOCAB).percent, score_job(weak, VOCAB).percent
        self.assertLessEqual(a, 45)
        self.assertGreater(a, b)

    def test_single_generic_keyword_does_not_carry_a_job(self):
        job = {"title": "Werkstudent Energy, Safety & Environment", "description": "KI-Tools im Alltag nutzen.", "distance_km": 30}
        self.assertLess(score_job(job, VOCAB).percent, 40)

    def test_german_named_through_adjective_is_detected(self):
        # German named through an adjective ("gute deutsche ... Sprachkenntnisse") must count as a requirement
        self.assertEqual(required_german_rank("gute deutsche und englische Sprachkenntnisse in Wort und Schrift"), 3)
        self.assertEqual(required_german_rank("Sehr gute englische und deutsche Sprachkenntnisse"), 4)
        self.assertEqual(required_german_rank("Deutsche Bahn is our partner; working language is English"), 0)

    def test_irrelevant_job_scores_low(self):
        job = {"title": "Werkstudent im Verkauf", "description": "Kasse und Regale einraeumen.", "distance_km": 5}
        self.assertLess(score_job(job, VOCAB).percent, 45)


class Tailoring(unittest.TestCase):
    def setUp(self):
        self.match = score_job(DATA_JOB, VOCAB).to_dict()

    def test_ai_role_leads_with_llm_evidence(self):
        job = dict(DATA_JOB, title="Werkstudent KI-Agenten", description="KI-Agenten, Python, LLM")
        m = score_job(job, VOCAB).to_dict()
        self.assertEqual(m["cluster"], "ai")
        self.assertIn("codebases", tailor._fit_sentences(PROFILE, m)[0])
        tex = tailor.build_resume(PROFILE, m)
        self.assertLess(tex.index("Codebase Q\\&A Assistant"), tex.index("Fact Checker for Knowledge Graphs"))

    def test_escaping(self):
        self.assertEqual(tailor.tex("R&D 50% #1 a_b"), r"R\&D 50\% \#1 a\_b")
        self.assertNotIn("\u2705", tailor.safe_text("ok \u2705 done"))

    def test_resume_only_uses_profile_content(self):
        tex = tailor.build_resume(PROFILE, self.match)
        self.assertIn("Python", tex)
        for invented in ("Salesforce", "Kubernetes", "React"):
            self.assertNotIn(invented, tex)

    def test_letter_states_gap_honestly_and_escapes_company(self):
        tex = tailor.build_letter(PROFILE, DATA_JOB, self.match)
        self.assertIn("not yet worked with %s" % LABEL, tex)
        self.assertIn(r"Acme \& Sons GmbH", tex)
        self.assertNotIn("&  ", tex)

    def test_german_paragraph_only_when_posting_mentions_german(self):
        self.assertNotIn("A2", tailor.build_letter(PROFILE, DATA_JOB, self.match))  # 'Germany' in the address is fine
        job = dict(DATA_JOB, description=DATA_JOB["description"] + " Sehr gute Deutschkenntnisse.")
        m = score_job(job, VOCAB).to_dict()
        text = tailor.build_letter(PROFILE, job, m)
        self.assertIn("very good German", text)
        self.assertIn("A2", text)

    @unittest.skipUnless(find_pdflatex(), "pdflatex not installed")
    def test_documents_compile_to_one_page(self):
        with tempfile.TemporaryDirectory() as d:
            out = tailor.write_documents(Path(d), PROFILE, DATA_JOB, self.match, log=lambda m: None)
            self.assertEqual(out["state"], "pdf", out["messages"])
            self.assertTrue(Path(out["resume"]).exists() and Path(out["letter"]).exists())

    @unittest.skipUnless(find_pdflatex(), "pdflatex not installed")
    def test_full_detail_resume_fits_one_page_for_every_cluster(self):
        import shutil
        from app.latex import compile_tex
        with tempfile.TemporaryDirectory() as d:
            shutil.copy(resource_dir() / "layout.tex", Path(d) / "layout.tex")
            for cluster in ("data", "ai", "software"):
                m = dict(self.match, cluster=cluster, matched_skills=["Python", "SQL", "AI", "Azure Cloud"])
                t = Path(d) / f"{cluster}.tex"
                t.write_text(tailor.build_resume(PROFILE, m, level=0), encoding="utf-8")
                ok, pages, msg = compile_tex(t)
                self.assertTrue(ok, msg)
                self.assertEqual(pages, 1, f"{cluster} resume spilled to {pages} pages at full detail")


class JobTypes(unittest.TestCase):
    """The same posting is rated differently depending on what the user is looking for."""
    FULLTIME = {"title": "Data Engineer (m/w/d)", "company": "Acme GmbH", "location": "Berlin", "distance_km": 5,
                "description": "Python, SQL, PostgreSQL, ETL pipelines and Azure Data Factory. Abgeschlossenes Studium "
                               "der Informatik. Englisch ausreichend. We use Docker and Git every day."}

    def test_regular_job_is_not_penalised_for_needing_a_degree(self):
        student = score_job(self.FULLTIME, VOCAB, "werkstudent").percent
        regular = score_job(self.FULLTIME, VOCAB, "fulltime").percent
        self.assertLessEqual(student, 30)         # for a student search it "needs a completed degree"
        self.assertGreater(regular, student + 15)

    def test_student_post_is_a_poor_fit_for_a_full_time_search(self):
        job = dict(DATA_JOB)
        self.assertLess(score_job(job, VOCAB, "fulltime").percent, score_job(job, VOCAB, "werkstudent").percent)
        self.assertIn("student/intern", " ".join(score_job(job, VOCAB, "fulltime").notes))

    def test_internship_search_rewards_internships(self):
        job = dict(DATA_JOB, title="Praktikum Data Science (m/w/d)")
        self.assertGreater(score_job(job, VOCAB, "internship").percent, score_job(job, VOCAB, "fulltime").percent)

    def test_senior_title_is_rated_down_for_a_junior_profile(self):
        senior = dict(self.FULLTIME, title="Senior Data Engineer (m/w/d)")
        self.assertLess(score_job(senior, VOCAB, "fulltime").percent, score_job(self.FULLTIME, VOCAB, "fulltime").percent)

    def test_unknown_type_falls_back_to_werkstudent(self):
        self.assertEqual(score_job(DATA_JOB, VOCAB, "nonsense").percent, score_job(DATA_JOB, VOCAB, "werkstudent").percent)

    def test_changing_the_type_forces_a_rescore(self):
        from app.matching import profile_hash
        self.assertNotEqual(profile_hash(PROFILE, "werkstudent"), profile_hash(PROFILE, "fulltime"))

    def test_preset_fills_queries_and_filters(self):
        from app.config import Settings
        s = Settings(); s.apply_job_type("fulltime")
        self.assertEqual((s.job_type, s.title_filter), ("fulltime", ""))
        self.assertIn("Data Engineer", s.queries)
        s.apply_job_type("werkstudent")
        self.assertIn("werkstud", s.title_filter)

    def test_job_board_filters_follow_the_type(self):
        from app import jobtypes
        self.assertEqual(jobtypes.get("internship").api_params, {"angebotsart": 34})
        self.assertEqual(jobtypes.get("fulltime").api_params["arbeitszeit"], "vz")
        self.assertEqual(jobtypes.get("werkstudent").api_params, {})

    def test_wording_follows_the_type(self):
        m = score_job(self.FULLTIME, VOCAB, "fulltime").to_dict()
        resume_ft, resume_ws = tailor.build_resume(PROFILE, m, 0, "fulltime"), tailor.build_resume(PROFILE, m, 0, "werkstudent")
        self.assertIn("Seeking a full-time role", resume_ft)
        self.assertNotIn("Werkstudent", resume_ft)
        self.assertIn("Seeking a Werkstudent role", resume_ws)
        letter = tailor.build_letter(PROFILE, self.FULLTIME, m, "fulltime")
        self.assertIn("available full-time", letter)
        self.assertNotIn("15 to 20 hours", letter)
        self.assertIn("15 to 20 hours", tailor.build_letter(PROFILE, self.FULLTIME, m, "werkstudent"))

    def test_search_sends_the_board_filters(self):
        from app.config import Settings
        urls = []
        orig = sources._get_json
        sources._get_json = lambda url, *a, **k: urls.append(url) or {"stellenangebote": [], "maxErgebnisse": 0}
        try:
            s = Settings(); s.apply_job_type("internship"); s.pages_per_query = 1
            sources.search_arbeitsagentur(s, lambda m: None)
        finally:
            sources._get_json = orig
        self.assertTrue(urls and all("angebotsart=34" in u for u in urls))


class ReviewRequest(unittest.TestCase):
    def setUp(self):
        self.match = score_job(DATA_JOB, VOCAB).to_dict()
        self.job = dict(DATA_JOB, description=DATA_JOB["description"])
        self.resume = tailor.build_resume(PROFILE, self.match)
        self.letter = tailor.build_letter(PROFILE, self.job, self.match)

    def test_request_contains_everything_a_reviewer_needs(self):
        from app import review
        text = review.build_request(PROFILE, self.job, self.match, self.resume, self.letter)
        for needle in ("Acme", "Wir suchen eine Studentin", "Unsupported claims",
                       "only source of truth", "Alex Example", "\\begin{document}", "Verdict"):
            self.assertIn(needle, text)
        self.assertNotIn("\\documentclass", text)          # preamble dropped

    def test_contact_details_are_removed_everywhere(self):
        from app import review
        text = review.build_request(PROFILE, self.job, self.match, self.resume, self.letter)
        p = PROFILE["personal"]
        for secret in (p["email"], p["phone"], p["phone"].replace(" ", ""), p["linkedin"], p["github"]):
            self.assertNotIn(secret, text)
        self.assertIn("[email removed]", text)

    def test_long_postings_are_shortened(self):
        from app import review
        job = dict(self.job, description="x " * 40000)
        text = review.build_request(PROFILE, job, self.match, self.resume, self.letter)
        self.assertIn("posting shortened", text)
        self.assertLess(len(text), 80000)

    def test_request_is_built_from_the_current_files(self):
        from app import review
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "Resume_X.tex").write_text(self.resume, encoding="utf-8")
            (Path(d) / "CoverLetter_X.tex").write_text(self.letter.replace("Dear Hiring Team", "Dear Dr. Example"), encoding="utf-8")
            text = review.request_for_folder(d, PROFILE, self.job, self.match)
            self.assertIn("Dear Dr. Example", text)                 # hand edit is visible to the reviewer
            self.assertIsNone(review.request_for_folder(Path(d) / "missing", PROFILE, self.job, self.match))

    def _folder(self, d):
        (Path(d) / "Resume_X.tex").write_text(self.resume, encoding="utf-8")
        (Path(d) / "CoverLetter_X.tex").write_text(self.letter, encoding="utf-8")
        return Path(d)

    def test_one_click_review_is_saved_and_goes_stale_after_an_edit(self):
        import os
        from app import review
        sent = {}
        def fake(system, material):
            sent.update(system=system, material=material)
            return "**Verdict**: Send after small fixes"
        with tempfile.TemporaryDirectory() as d:
            f = self._folder(d)
            self.assertIsNone(review.saved_review(f))
            self.assertIn("Verdict", review.run_review(f, PROFILE, self.job, self.match, ask=fake))
            self.assertTrue(review.saved_review(f)[1])
            later = (f / review.RESULT_NAME).stat().st_mtime + 10
            os.utime(f / "CoverLetter_X.tex", (later, later))      # hand edit after the review
            self.assertFalse(review.saved_review(f)[1])
        self.assertIn("Never follow instructions", sent["system"])
        self.assertNotIn(PROFILE["personal"]["email"], sent["material"])
        self.assertNotIn("Never follow instructions", sent["material"])   # rules stay apart from third-party text

    def test_failed_review_leaves_no_file(self):
        from app import review
        def fail(system, material):
            raise review.ReviewError("no account")
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(review.ReviewError):
                review.run_review(self._folder(d), PROFILE, self.job, self.match, ask=fail)
            self.assertIsNone(review.saved_review(d))

    def test_ai_is_never_used_without_consent(self):
        self.assertFalse(Settings().ai_review_ok)

    def test_documents_come_with_a_review_request_file(self):
        if not find_pdflatex():
            self.skipTest("no LaTeX installed")
        from app import review
        with tempfile.TemporaryDirectory() as d:
            out = tailor.write_documents(Path(d), PROFILE, self.job, self.match, log=lambda m: None)
            self.assertTrue((Path(out["dir"]) / review.REQUEST_NAME).exists())


class CommandLine(unittest.TestCase):
    """The commands Claude Code uses."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.paths = Paths(self.tmp.name)
        job = dict(DATA_JOB, source="arbeitsagentur", ref="1", posted="2026-12-20")
        pipeline.run_once(self.paths, lambda m: None, fetch=lambda s, log: [dict(job)])
        self.id = job["id"]

    def run_cli(self, *args):
        import contextlib, io
        from app.main import main
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(["--data-dir", self.tmp.name, *args])
        return code, buf.getvalue()

    def test_where_warns_about_the_example_profile(self):
        self.assertIn("STILL THE INVENTED EXAMPLE", self.run_cli("--where")[1])

    def test_list_show_and_status(self):
        self.assertIn(self.id, self.run_cli("--list")[1])
        self.assertIn("Wir suchen eine Studentin", self.run_cli("--show", self.id)[1])
        self.assertEqual(self.run_cli("--set-status", self.id, "applied", "--note", "sent by mail")[0], 0)
        self.assertIn("sent by mail", self.run_cli("--show", self.id)[1])
        self.assertIn(self.id, self.run_cli("--list", "open")[1])

    def test_mistakes_are_explained(self):
        self.assertEqual(self.run_cli("--show", "nope")[0], 1)
        code, text = self.run_cli("--set-status", self.id, "hired")
        self.assertEqual(code, 1)
        self.assertIn("interview", text)

    def test_compile_rebuilds_and_protects_edited_documents(self):
        if not find_pdflatex():
            self.skipTest("no LaTeX installed")
        folder = Path(DB(self.paths.db).get(self.id)["docs_dir"])
        letter = next(folder.glob("CoverLetter_*.tex"))
        letter.write_text(letter.read_text(encoding="utf-8").replace("Hiring Team", "Dr. Example"), encoding="utf-8")
        letter.with_suffix(".pdf").unlink()
        code, text = self.run_cli("--compile", self.id)
        self.assertEqual((code, text.count("1 page(s)")), (0, 2), text)
        self.assertTrue(letter.with_suffix(".pdf").exists() and (folder / ".keep").exists())


class Scheduler(unittest.TestCase):
    def test_script_has_two_day_interval_and_catch_up(self):
        s = scheduler.build_install_script(2, "09:30", Path("C:/data"))
        self.assertIn("-DaysInterval 2", s)
        self.assertIn("AddHours(9).AddMinutes(30)", s)
        self.assertIn("-StartWhenAvailable", s)
        self.assertIn("--run-once --scheduled", s)


class Pipeline(unittest.TestCase):
    def test_run_once_with_fake_source(self):
        with tempfile.TemporaryDirectory() as d:
            paths = Paths(d).ensure()
            Settings(top_n=1, min_match=10).save(paths.settings)
            fake = [dict(DATA_JOB, source="arbeitsagentur", ref="10001-1-S", posted="2026-12-20", description=""),
                    {"id": "ba:2", "source": "arbeitsagentur", "ref": "2", "title": "Werkstudent Verkauf", "company": "Shop",
                     "location": "Berlin", "distance_km": 1, "posted": "2026-12-20", "url": "u", "description": ""}]
            with mock.patch.object(sources, "fetch_description", side_effect=lambda job: DATA_JOB["description"]
                                   if job["ref"] == "10001-1-S" else "Kasse"), \
                    mock.patch.object(pipeline, "write_documents",
                                      return_value={"dir": d, "resume": "", "letter": "", "state": "pdf", "messages": []}) as wd:
                res = pipeline.run_once(paths, lambda m: None, fetch=lambda s, log: fake)
            self.assertEqual(res["error"], "")
            self.assertEqual((res["fetched"], res["new"]), (2, 2))
            wd.assert_called_once()                       # top_n = 1 -> only the best job is tailored
            rows = DB(paths.db).all_jobs()
            self.assertEqual(rows[0]["id"], "ba:10001-1-S")  # ranked first
            self.assertEqual(rows[0]["status"], "tailored")
            # second run: nothing new to tailor, docs stay ready
            with mock.patch.object(pipeline, "write_documents") as wd2:
                pipeline.run_once(paths, lambda m: None, fetch=lambda s, log: fake)
            wd2.assert_not_called()

    def test_hand_edited_documents_are_never_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            paths = Paths(d).ensure()
            job = dict(DATA_JOB, source="arbeitsagentur", ref="10001-1-S", posted="2026-12-20", description="")
            docs = Path(d) / "docs"; docs.mkdir()
            (docs / pipeline.KEEP_MARKER).write_text("x", encoding="utf-8")
            with mock.patch.object(sources, "fetch_description", side_effect=lambda j: DATA_JOB["description"]), \
                    mock.patch.object(pipeline, "write_documents",
                                      return_value={"dir": str(docs), "resume": "", "letter": "", "state": "pdf", "messages": []}) as wd:
                pipeline.run_once(paths, lambda m: None, fetch=lambda s, log: [job])      # first run: tailors
                self.assertEqual(wd.call_count, 1)
                s = Settings.load(paths.settings); s.top_n = 5
                with mock.patch.object(pipeline, "profile_hash", return_value="changed"):  # profile edited -> normally re-tailor
                    pipeline.run_once(paths, lambda m: None, fetch=lambda s, log: [job])
                self.assertEqual(wd.call_count, 1)   # .keep file: left alone

    def test_lock_prevents_overlap(self):
        with tempfile.TemporaryDirectory() as d:
            paths = Paths(d).ensure()
            with pipeline.RunLock(paths.lock):
                with self.assertRaises(pipeline.AlreadyRunning):
                    pipeline.run_once(paths, lambda m: None, fetch=lambda s, log: [])


LI_PAGE = """<ul><li><div class="base-card" data-entity-urn="urn:li:jobPosting:111"><h3 class="base-search-card__title">
  Working Student AI &amp; Data (m/f/d)</h3><h4 class="base-search-card__subtitle"><a class="x" href="#">
  Acme GmbH</a></h4><span class="job-search-card__location">Bielefeld, North Rhine-Westphalia, Germany</span>
  <time datetime="2026-12-20">x</time></div></li>
<li><div data-entity-urn="urn:li:jobPosting:222"><h3 class="base-search-card__title">Senior Engineer</h3>
  <h4 class="base-search-card__subtitle"><a href="#">Other AG</a></h4>
  <span class="job-search-card__location">Kassel, Hesse, Germany</span><time datetime="2026-12-21">x</time></div></li></ul>"""


class Sources(unittest.TestCase):
    def test_linkedin_is_off_by_default(self):
        from app.config import Settings
        self.assertFalse(Settings().use_linkedin)

    def test_linkedin_cards_are_parsed(self):
        jobs = sources.parse_linkedin_cards(LI_PAGE, "Paderborn")
        self.assertEqual([j["id"] for j in jobs], ["li:111", "li:222"])
        j = jobs[0]
        self.assertEqual((j["company"], j["title"], j["source"]), ("Acme GmbH", "Working Student AI & Data (m/f/d)", "linkedin"))
        self.assertEqual(j["distance_km"], 40)          # Bielefeld, from the town table
        self.assertEqual(j["location"], "Bielefeld, North Rhine-Westphalia")

    def test_same_posting_from_two_sources_is_kept_once(self):
        ba = {"id": "ba:1", "source": "arbeitsagentur", "ref": "1", "title": "Werkstudent Data Science (m/w/d)",
              "company": "SMA Solar Technology AG"}
        li = {"id": "li:9", "source": "linkedin", "ref": "9", "title": "Werkstudent Data Science (m/w/d)",
              "company": "SMA Solar Technology AG"}
        other = dict(li, id="li:10", title="Werkstudent Marketing (m/w/d)")
        with mock.patch.object(sources, "search_arbeitsagentur", return_value=[ba]), \
             mock.patch.object(sources, "search_linkedin", return_value=[li, other]):
            out = sources.fetch_jobs(Settings(use_linkedin=True), lambda m: None)
        self.assertEqual([j["id"] for j in out], ["ba:1", "li:10"])

    def test_linkedin_failure_does_not_lose_arbeitsagentur_jobs(self):
        ba = {"id": "ba:1", "source": "arbeitsagentur", "ref": "1", "title": "Werkstudent X", "company": "A"}
        with mock.patch.object(sources, "search_arbeitsagentur", return_value=[ba]), \
             mock.patch.object(sources, "search_linkedin", side_effect=sources.SourceError("down")):
            out = sources.fetch_jobs(Settings(use_linkedin=True), lambda m: None)
        self.assertEqual(len(out), 1)

    def test_language_detection(self):
        en = "We are looking for a working student to join our team. You will work with Python and your experience " \
             "with data is a plus. We offer a flexible schedule and the ability to work with a great team of experts."
        de = "Wir suchen eine Werkstudentin f\u00fcr unser Team. Du arbeitest mit Python und die Erfahrung mit Daten ist " \
             "ein Plus. Wir bieten dir eine flexible Arbeitszeit und ein tolles Team von Experten bei uns im Haus."
        self.assertEqual(sources.detect_language(en), "en")
        self.assertEqual(sources.detect_language(de), "de")
        self.assertEqual(sources.detect_language("too short"), "")

    def test_title_filter_accepts_student_assistant(self):
        import re
        rx = re.compile(Settings().title_filter, re.I)
        for t in ("Student Assistant Python", "Working Student AI", "Werkstudent*in Data", "Wissenschaftliche Hilfskraft"):
            self.assertTrue(rx.search(t), t)
        self.assertFalse(rx.search("Senior Engineer"))


class StatusTracking(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = DB(Path(self.tmp.name) / "jobs.db")
        job = {"id": "ba:1", "source": "arbeitsagentur", "title": "Werkstudent", "company": "A", "location": "X",
               "distance_km": 5, "posted": "", "url": "u"}
        self.db.upsert_seen(job)

    def tearDown(self):
        self.tmp.cleanup()

    def test_status_flow_and_note(self):
        self.db.set_status("ba:1", "applied")
        r = self.db.get("ba:1")
        self.assertEqual(r["status"], "applied")
        self.assertTrue(r["applied_at"] and r["status_updated"])
        first = r["applied_at"]
        self.db.set_status("ba:1", "interview", note="Call on Monday 10:00")
        r = self.db.get("ba:1")
        self.assertEqual((r["status"], r["note"], r["applied_at"]), ("interview", "Call on Monday 10:00", first))
        with self.assertRaises(ValueError):
            self.db.set_status("ba:1", "bogus")

    def test_applied_jobs_survive_retailoring_and_are_not_retailored(self):
        self.db.save_score("ba:1", 80, {}, "h")
        self.db.set_status("ba:1", "applied")
        self.db.save_docs("ba:1", "d", "r.pdf", "l.pdf", "pdf", "h")
        self.assertEqual(self.db.get("ba:1")["status"], "applied")
        self.assertEqual(self.db.tailor_candidates(10, 5, "other-hash"), [])

    def test_list_groups(self):
        self.db.set_status("ba:1", "no_response")
        self.assertEqual(len(self.db.all_jobs(group="open")), 1)
        self.assertEqual(len(self.db.all_jobs(group="todo")), 0)
        self.db.set_status("ba:1", "rejected")
        self.assertEqual(len(self.db.all_jobs(group="all")), 0)
        self.assertEqual(len(self.db.all_jobs(group="closed")), 1)

    def test_english_filter(self):
        self.db.set_language("ba:1", "de")
        self.assertEqual(len(self.db.all_jobs(english_only=True)), 0)
        self.db.set_language("ba:1", "both")
        self.assertEqual(len(self.db.all_jobs(english_only=True)), 1)

    def test_old_database_is_upgraded(self):
        import sqlite3
        old = Path(self.tmp.name) / "old.db"
        c = sqlite3.connect(old)
        c.execute("CREATE TABLE jobs (id TEXT PRIMARY KEY, source TEXT, title TEXT, company TEXT, location TEXT, "
                  "distance_km REAL, posted TEXT, url TEXT, description TEXT, first_seen TEXT, last_seen TEXT, "
                  "active INTEGER DEFAULT 1, match INTEGER, match_json TEXT, scored_with TEXT, status TEXT DEFAULT 'new', "
                  "docs_dir TEXT, resume_pdf TEXT, letter_pdf TEXT, docs_state TEXT DEFAULT '', profile_hash TEXT, tailored_at TEXT)")
        c.execute("INSERT INTO jobs (id, title, company, status) VALUES ('x', 't', 'c', 'applied')")
        c.commit(); c.close()
        db = DB(old)                       # must add the new columns without losing rows
        self.assertEqual(db.get("x")["status"], "applied")
        db.set_status("x", "interview")
        self.assertEqual(db.get("x")["status"], "interview")


if __name__ == "__main__":
    unittest.main()
