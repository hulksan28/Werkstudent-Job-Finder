"""Tkinter front end: ranked job list, one-click access to the ready documents, schedule controls."""
from __future__ import annotations

import json
import os
import queue
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk

from . import __version__, jobtypes, review, scheduler
from .config import APP_NAME, Paths, Settings
from .db import DB, STATUS_LABEL, STATUSES
from .latex import find_pdflatex
from .matching import profile_hash
from .pipeline import KEEP_MARKER, AlreadyRunning, file_logger, load_profile, run_once
from .tailor import write_documents

DOC_LABEL = {"pdf": "Ready", "tex-only": "LaTeX only", "error": "Error", "": "-"}
LANG_LABEL = {"en": "EN", "de": "DE", "both": "EN+DE", "": "-"}
GROUPS = {"Active (to do + applied)": "all", "To do (not applied yet)": "todo",
          "Applied / waiting for answer": "open", "Closed (rejected, withdrawn, dismissed)": "closed"}


def open_path(path: str) -> None:
    if path and os.path.exists(path):
        os.startfile(path)  # noqa: S606 - opens with the user's default app (Windows)
    else:
        messagebox.showinfo(APP_NAME, "That file does not exist (yet).")


class SettingsDialog(tk.Toplevel):
    def __init__(self, app: "App"):
        super().__init__(app)
        self.app = app
        self.title("Settings")
        self.resizable(False, False)
        self.transient(app)
        s = app.settings
        f = ttk.Frame(self, padding=12)
        f.grid()
        self.vars = {k: tk.StringVar(value=str(getattr(s, k))) for k in
                     ("city", "radius_km", "top_n", "min_match", "schedule_every_days", "schedule_time")}
        self.type_labels = {jt.label: jt.key for jt in jobtypes.PRESETS.values()}
        self.type_var = tk.StringVar(value=jobtypes.get(s.job_type).label)
        ttk.Label(f, text="What are you looking for?").grid(row=0, column=0, sticky="w", pady=(0, 6))
        chooser = ttk.Combobox(f, textvariable=self.type_var, values=list(self.type_labels), state="readonly", width=30)
        chooser.grid(row=0, column=1, sticky="w", padx=8, pady=(0, 6))
        chooser.bind("<<ComboboxSelected>>", self.on_type_change)
        rows = [None, ("City", "city"), ("Search radius (km)", "radius_km"), ("Tailor documents for the top N jobs", "top_n"),
                ("Minimum match % to tailor", "min_match"), ("Run every (days)", "schedule_every_days"),
                ("Run at (HH:MM)", "schedule_time")]
        for r, item in enumerate(rows):
            if item is None:
                continue
            label, key = item
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=2)
            ttk.Entry(f, textvariable=self.vars[key], width=14).grid(row=r, column=1, sticky="w", padx=8)
        ttk.Label(f, text="Search queries (one per line)").grid(row=len(rows), column=0, sticky="nw", pady=(8, 2))
        self.queries = tk.Text(f, width=34, height=8)
        self.queries.grid(row=len(rows), column=1, padx=8, pady=(8, 2))
        self.queries.insert("1.0", "\n".join(s.queries))
        r = len(rows) + 1
        self.use_li = tk.BooleanVar(value=s.use_linkedin)
        ttk.Checkbutton(f, text="Also search LinkedIn (public pages; against LinkedIn terms, see README)", variable=self.use_li).grid(
            row=r, column=0, columnspan=2, sticky="w", pady=(8, 2))
        ttk.Label(f, text="LinkedIn queries (one per line)").grid(row=r + 1, column=0, sticky="nw", pady=2)
        self.web_queries = tk.Text(f, width=34, height=6)
        self.web_queries.grid(row=r + 1, column=1, padx=8, pady=2)
        self.web_queries.insert("1.0", "\n".join(s.web_queries))
        rows = rows + [None, None]
        btns = ttk.Frame(f)
        btns.grid(row=len(rows) + 1, column=0, columnspan=2, pady=(10, 0), sticky="e")
        ttk.Button(btns, text="Save", command=self.save).pack(side="left", padx=4)
        ttk.Button(btns, text="Save and update schedule", command=lambda: self.save(schedule=True)).pack(side="left", padx=4)
        ttk.Button(btns, text="Remove schedule", command=self.remove_schedule).pack(side="left", padx=4)
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side="left", padx=4)

    def on_type_change(self, _event=None) -> None:
        """Picking a job type refills the search words with that type's defaults (still editable before saving)."""
        jt = jobtypes.get(self.type_labels[self.type_var.get()])
        self.queries.delete("1.0", "end")
        self.queries.insert("1.0", "\n".join(jt.queries))
        self.web_queries.delete("1.0", "end")
        self.web_queries.insert("1.0", "\n".join(jt.web_queries))

    def save(self, schedule: bool = False) -> None:
        try:
            s = self.app.settings
            new_type = self.type_labels[self.type_var.get()]
            if new_type != s.job_type:
                s.apply_job_type(new_type)   # also resets the title filter; the queries box below overrides the queries
            s.city = self.vars["city"].get().strip() or "Berlin"
            s.radius_km = int(self.vars["radius_km"].get())
            s.top_n = int(self.vars["top_n"].get())
            s.min_match = int(self.vars["min_match"].get())
            s.schedule_every_days = max(1, int(self.vars["schedule_every_days"].get()))
            hh, mm = self.vars["schedule_time"].get().split(":")
            assert 0 <= int(hh) < 24 and 0 <= int(mm) < 60
            s.schedule_time = f"{int(hh):02d}:{int(mm):02d}"
            s.queries = [q.strip() for q in self.queries.get("1.0", "end").splitlines() if q.strip()]
            s.use_linkedin = bool(self.use_li.get())
            s.web_queries = [q.strip() for q in self.web_queries.get("1.0", "end").splitlines() if q.strip()]
        except (ValueError, AssertionError):
            messagebox.showerror(APP_NAME, "Please check the numbers and the time format (HH:MM).", parent=self)
            return
        s.save(self.app.paths.settings)
        if schedule:
            ok, msg = scheduler.install(s.schedule_every_days, s.schedule_time, self.app.paths.root)
            messagebox.showinfo(APP_NAME, msg if ok else f"Could not create the schedule:\n{msg}", parent=self)
            self.app.refresh_schedule_label()
        self.destroy()

    def remove_schedule(self) -> None:
        ok, msg = scheduler.remove()
        messagebox.showinfo(APP_NAME, "Schedule removed." if ok else f"Nothing removed:\n{msg}", parent=self)
        self.app.refresh_schedule_label()


class App(tk.Tk):
    def __init__(self, paths: Paths):
        super().__init__()
        self.paths = paths.ensure()
        self.settings = Settings.load(self.paths.settings)
        self.db = DB(self.paths.db)
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self.title(f"{APP_NAME} {__version__}")
        self.geometry("1180x760")
        self.minsize(900, 600)
        self._build()
        self.reload()
        self.refresh_schedule_label()
        self.after(150, self._poll)

    # ------------------------------------------------------------ layout
    def _build(self) -> None:
        bar = ttk.Frame(self, padding=(8, 8, 8, 4))
        bar.pack(fill="x")
        self.run_btn = ttk.Button(bar, text="Fetch jobs and tailor now", command=self.start_run)
        self.run_btn.pack(side="left")
        ttk.Button(bar, text="Open documents folder", command=lambda: open_path(str(self.paths.applications))).pack(side="left", padx=6)
        ttk.Button(bar, text="Edit profile", command=lambda: open_path(str(self.paths.profile))).pack(side="left")
        ttk.Button(bar, text="Settings and schedule", command=lambda: SettingsDialog(self)).pack(side="left", padx=6)
        self.sched_lbl = ttk.Label(bar, text="")
        self.sched_lbl.pack(side="right")

        self.banner = ttk.Label(self, foreground="#9c4a00", padding=(10, 0))
        self.banner.pack(fill="x")

        flt = ttk.Frame(self, padding=(8, 0, 8, 4))
        flt.pack(fill="x")
        ttk.Label(flt, text="Show:").pack(side="left")
        self.group = tk.StringVar(value=list(GROUPS)[0])
        gb = ttk.Combobox(flt, textvariable=self.group, values=list(GROUPS), state="readonly", width=38)
        gb.pack(side="left", padx=6)
        gb.bind("<<ComboboxSelected>>", lambda e: self.reload())
        self.english_only = tk.BooleanVar(value=False)
        ttk.Checkbutton(flt, text="English-language postings only", variable=self.english_only,
                        command=self.reload).pack(side="left", padx=12)

        cols = ("match", "company", "title", "location", "km", "lang", "posted", "docs", "status")
        heads = ("Match", "Company", "Role", "Location", "km", "Lang", "Posted", "Documents", "Status")
        widths = (55, 190, 320, 140, 45, 50, 85, 85, 130)
        mid = ttk.Frame(self, padding=(8, 0))
        mid.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(mid, columns=cols, show="headings", selectmode="browse", height=12)
        for c, h, w in zip(cols, heads, widths):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor="center" if c in ("match", "km", "lang", "posted", "docs") else "w")
        sb = ttk.Scrollbar(mid, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.tag_configure("hi", background="#e2f0d9")
        self.tree.tag_configure("mid", background="#fff2cc")
        self.tree.tag_configure("lo", foreground="#777777")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.show_detail())
        self.tree.bind("<Double-1>", lambda e: self.open_resume())

        acts = ttk.Frame(self, padding=(8, 6))
        acts.pack(fill="x")
        for text, cmd in (("Resume PDF", self.open_resume), ("Cover letter PDF", self.open_letter),
                          ("Open folder", self.open_folder), ("Job page", self.open_job),
                          ("AI review", self.ai_review),
                          ("Copy AI review request", self.copy_review), ("Re-tailor", self.retailor)):
            ttk.Button(acts, text=text, command=cmd).pack(side="left", padx=(0, 6))
        self.show_all = tk.BooleanVar(value=False)
        ttk.Checkbutton(acts, text="Show expired postings", variable=self.show_all, command=self.reload).pack(side="right")

        st = ttk.LabelFrame(self, text="Application status (update it when you hear back)", padding=(8, 4))
        st.pack(fill="x", padx=8, pady=(0, 4))
        self.status_var = tk.StringVar()
        self.status_box = ttk.Combobox(st, textvariable=self.status_var, values=[l for _, l, _ in STATUSES],
                                       state="readonly", width=24)
        self.status_box.pack(side="left")
        ttk.Button(st, text="Set status", command=self.apply_status).pack(side="left", padx=6)
        ttk.Label(st, text="Note:").pack(side="left", padx=(12, 2))
        self.note_var = tk.StringVar()
        ttk.Entry(st, textvariable=self.note_var, width=50).pack(side="left", fill="x", expand=True)
        ttk.Button(st, text="Save note", command=self.save_note).pack(side="left", padx=6)
        self.status_info = ttk.Label(st, text="", foreground="#555555")
        self.status_info.pack(side="left", padx=6)

        self.detail = tk.Text(self, height=11, wrap="word", state="disabled", padx=8, pady=6)
        self.detail.pack(fill="x", padx=8)
        self.log = tk.Text(self, height=6, wrap="word", state="disabled", background="#f4f4f4", padx=6)
        self.log.pack(fill="x", padx=8, pady=(6, 8))

    # ------------------------------------------------------------ data
    def reload(self) -> None:
        keep = self.selected_id()
        self.tree.delete(*self.tree.get_children())
        for r in self.db.all_jobs(only_active=not self.show_all.get(), group=GROUPS[self.group.get()],
                                  english_only=self.english_only.get()):
            m = r["match"] or 0
            tag = "hi" if m >= 65 else "mid" if m >= 45 else "lo"
            km = "" if r["distance_km"] is None else int(r["distance_km"])
            self.tree.insert("", "end", iid=r["id"], tags=(tag,), values=(
                f"{m}%", r["company"], r["title"], r["location"], km, LANG_LABEL.get(r["language"] or "", "-"),
                (r["posted"] or "")[:10], DOC_LABEL.get(r["docs_state"] or "", "-"),
                STATUS_LABEL.get(r["status"], r["status"])))
        if keep and self.tree.exists(keep):
            self.tree.selection_set(keep)
        pl = find_pdflatex()
        self.banner.config(text="" if pl else "LaTeX (MiKTeX) not found: documents are saved as .tex only. "
                                               "Install with:  winget install MiKTeX.MiKTeX")
        last = self.db.last_run()
        if last and last["finished"]:
            self.log_line(f"Last refresh {last['finished'].replace('T', ' ')} ({last['trigger']}): "
                          f"{last['fetched']} found, {last['new_jobs']} new, {last['tailored']} documents."
                          + (f" Error: {last['error']}" if last["error"] else ""), replace_first=True)

    def selected_id(self) -> str | None:
        sel = self.tree.selection()
        return sel[0] if sel else None

    def selected_row(self):
        jid = self.selected_id()
        if not jid:
            messagebox.showinfo(APP_NAME, "Select a job first.")
            return None
        return self.db.get(jid)

    def show_detail(self) -> None:
        jid = self.selected_id()
        self.detail.config(state="normal")
        self.detail.delete("1.0", "end")
        if jid:
            r = self.db.get(jid)
            self.status_var.set(STATUS_LABEL.get(r["status"], ""))
            self.note_var.set(r["note"] or "")
            when = (r["status_updated"] or "")[:10]
            self.status_info.config(text=(f"updated {when}" if when else "")
                                    + (f", first applied {r['applied_at'][:10]}" if r["applied_at"] else ""))
            if r["match_json"]:
                m = json.loads(r["match_json"])
                p = m["parts"]
                self.detail.insert("end", f"{r['title']} - {r['company']}\n", )
                self.detail.insert("end",
                    f"Match {m['percent']}% (heuristic score, not a probability): skills {p['skills']}, title {p['title']}, "
                    f"role {p['role']}, distance {p['distance']}, German {p['german']}\n"
                    f"Matched skills: {', '.join(m['matched_skills']) or '-'}\n"
                    f"Not in your profile: {', '.join(m['gaps'].values()) or '-'}\n"
                    f"German asked: {['not mentioned', '', 'basic', 'good', 'very good'][m['german_required']] if m['german_required'] < 5 else 'native'}\n"
                    + ("".join(f"Note: {n}\n" for n in m["notes"])) + "\n")
            self.detail.insert("end", (r["description"] or "(no description loaded)")[:3000])
        self.detail.config(state="disabled")

    # ------------------------------------------------------------ actions
    def open_resume(self):
        r = self.selected_row()
        if r:
            open_path(r["resume_pdf"] or "")

    def open_letter(self):
        r = self.selected_row()
        if r:
            open_path(r["letter_pdf"] or "")

    def open_folder(self):
        r = self.selected_row()
        if r:
            open_path(r["docs_dir"] or str(self.paths.applications))

    def ai_review(self):
        """One click: show the saved opinion if the documents have not changed since, otherwise ask Claude for one."""
        r = self.selected_row()
        if not r or self.busy:
            return
        if not r["docs_dir"] or not r["match_json"]:
            messagebox.showinfo(APP_NAME, "There are no documents for this job yet.")
            return
        saved = review.saved_review(r["docs_dir"])
        if saved and saved[1]:
            self.show_review(dict(r), saved[0])
        else:
            self.start_review(dict(r))

    def start_review(self, row: dict):
        if self.busy:
            return
        if not self.settings.ai_review_ok:
            if not messagebox.askyesno(
                    APP_NAME, "The AI review sends this job posting, your profile, your resume and your cover letter to "
                              "Anthropic (Claude), using your own Anthropic account. Your name is included; email, "
                              "phone, LinkedIn and GitHub are removed. Each review costs a small amount.\n\n"
                              "It only happens when you click the button. Continue, and don't ask again?"):
                return
            self.settings.ai_review_ok = True
            self.settings.save(self.paths.settings)
        self._start(lambda: self._review_worker(row))

    def _review_worker(self, row: dict):
        log = self._logger()
        try:
            log(f"AI review: {row['company']} - {row['title']} (this can take a minute) ...")
            text = review.run_review(row["docs_dir"], load_profile(self.paths), row, json.loads(row["match_json"]),
                                     self.settings.job_type)
            log("AI review finished.")
            self.q.put(("review", (row, text)))
        except review.ReviewError as e:
            log("AI review not possible: " + str(e).splitlines()[0])
            self.q.put(("error", str(e)))
        except Exception as e:  # noqa: BLE001
            log(f"ERROR: {type(e).__name__}: {e}")
            self.q.put(("error", f"The AI review failed: {type(e).__name__}"))
        finally:
            self.q.put(("done", None))

    def show_review(self, row: dict, text: str):
        win = tk.Toplevel(self)
        win.title(f"AI review: {row['company']} - {row['title']}")
        win.geometry("820x620")
        bar = ttk.Frame(win, padding=8)
        bar.pack(side="bottom", fill="x")
        ttk.Label(bar, text="An opinion, not a fact check. You decide what to change.").pack(side="left")
        ttk.Button(bar, text="Close", command=win.destroy).pack(side="right")
        ttk.Button(bar, text="Review again", command=lambda: (win.destroy(), self.start_review(row))).pack(side="right", padx=6)
        ttk.Button(bar, text="Open folder", command=lambda: open_path(row["docs_dir"])).pack(side="right")
        box = tk.Text(win, wrap="word", padx=12, pady=10, font=("Segoe UI", 10))
        scroll = ttk.Scrollbar(win, command=box.yview)
        box.config(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        box.pack(fill="both", expand=True)
        box.insert("1.0", text.replace("**", ""))
        box.config(state="disabled")
        return win

    def copy_review(self):
        """Puts a ready-made review request on the clipboard; the user decides which AI (if any) to paste it into."""
        r = self.selected_row()
        if not r:
            return
        if not r["docs_dir"] or not r["match_json"]:
            messagebox.showinfo(APP_NAME, "There are no documents for this job yet.")
            return
        text = review.request_for_folder(r["docs_dir"], load_profile(self.paths), dict(r), json.loads(r["match_json"]),
                                         self.settings.job_type)
        if not text:
            messagebox.showinfo(APP_NAME, "The .tex files for this job were not found.")
            return
        self.clipboard_clear()
        self.clipboard_append(text)
        messagebox.showinfo(APP_NAME, "The review request is on your clipboard: paste it into an AI assistant you trust "
                                      "(Claude, ChatGPT, a local model).\n\nIt contains your CV content and the job "
                                      "posting, so it goes to whoever you paste it to. Email, phone, LinkedIn and GitHub "
                                      "were removed. Copying sends nothing.\n\nThe same text is saved as "
                                      f"{review.REQUEST_NAME} in the job folder. Hand edits to your .tex files are included.")

    def open_job(self):
        r = self.selected_row()
        if r and r["url"]:
            webbrowser.open(r["url"])

    def apply_status(self):
        r = self.selected_row()
        if not r:
            return
        key = next((k for k, label, _ in STATUSES if label == self.status_var.get()), None)
        if key is None:
            messagebox.showinfo(APP_NAME, "Choose a status first.")
            return
        self.db.set_status(r["id"], key, note=self.note_var.get().strip())
        self.reload()
        self.show_detail()

    def save_note(self):
        r = self.selected_row()
        if r:
            self.db.set_note(r["id"], self.note_var.get().strip())
            self.log_line("Note saved.")

    def retailor(self):
        r = self.selected_row()
        if not r or self.busy:
            return
        if not r["match_json"]:
            messagebox.showinfo(APP_NAME, "This job has no description yet, so it cannot be scored.")
            return
        if r["docs_dir"] and (Path(r["docs_dir"]) / KEEP_MARKER).exists() and not messagebox.askyesno(
                APP_NAME, "These documents were edited by hand and are protected.\n\nRe-tailoring replaces your edits. Continue?"):
            return
        self._start(lambda: self._retailor_worker(dict(r)))

    # ------------------------------------------------------------ background work
    def start_run(self):
        self._start(self._run_worker)

    def _start(self, target):
        if self.busy:
            return
        self.busy = True
        self.run_btn.config(state="disabled")
        threading.Thread(target=target, daemon=True).start()

    def _logger(self):
        return file_logger(self.paths, echo=lambda m: self.q.put(("log", m)))

    def _run_worker(self):
        log = self._logger()
        try:
            run_once(self.paths, log, trigger="manual")
        except AlreadyRunning as e:
            log(str(e))
        finally:
            self.q.put(("done", None))

    def _retailor_worker(self, row: dict):
        log = self._logger()
        try:
            profile = load_profile(self.paths)
            match = json.loads(row["match_json"])
            log(f"Re-tailoring {row['company']} - {row['title']}")
            out = write_documents(self.paths.applications, profile, row, match, existing=row["docs_dir"], log=log,
                                  job_type=self.settings.job_type)
            self.db.save_docs(row["id"], out["dir"], out["resume"], out["letter"], out["state"], profile_hash(profile, self.settings.job_type))
            log("Documents updated.")
        except Exception as e:  # noqa: BLE001
            log(f"ERROR: {e}")
        finally:
            self.q.put(("done", None))

    def _poll(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self.log_line(payload)
                elif kind == "done":
                    self.busy = False
                    self.run_btn.config(state="normal")
                    self.reload()
                    self.show_detail()
                elif kind == "review":
                    self.show_review(*payload)
                elif kind == "error":
                    messagebox.showinfo(APP_NAME, payload)
                elif kind == "sched":
                    self.sched_lbl.config(text=payload)
        except queue.Empty:
            pass
        self.after(150, self._poll)

    def log_line(self, text: str, replace_first: bool = False) -> None:
        self.log.config(state="normal")
        if replace_first:
            self.log.delete("1.0", "end")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.config(state="disabled")

    def refresh_schedule_label(self) -> None:
        def work():
            try:
                st = scheduler.status()
            except Exception:  # noqa: BLE001
                st = {"installed": False, "next_run": ""}
            if st["installed"]:
                text = f"Scheduled: every {self.settings.schedule_every_days} days. Next run: {st['next_run']}"
            else:
                text = "No schedule yet (open Settings and schedule)"
            self.q.put(("sched", text))
        threading.Thread(target=work, daemon=True).start()


def launch(paths: Paths) -> None:
    App(paths).mainloop()
