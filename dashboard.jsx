import React, { useEffect, useMemo, useRef, useState } from "react";

const DEFAULT_API_BASE = "http://127.0.0.1:8000";

const initialForm = {
  base_url: "https://lms.iiitkottayam.ac.in/",
  class_url: "https://lms.iiitkottayam.ac.in/mod/bigbluebuttonbn/view.php?id=14908",
  course_url: "https://lms.iiitkottayam.ac.in/course/view.php?id=494",
  course_name: "Mlops Batch 2",
  username: "",
  password: "",
  join_text: "Join online class",
  audio_mode: "listen-only",
  headless: true,
  low_resource_mode: true,
  force_login: false,
  cookies_file: "",
  run_async: true,
  attendance_assist: false,
  attendance_keywords: "attendance,present,respond,yes sir,yes mam",
  attendance_response: "Present sir",
  attendance_watch_minutes: 60,
  attendance_poll_sec: 15,
  attendance_cooldown_sec: 180,
};

function toPayload(form) {
  const keywords = form.attendance_keywords
    .split(",")
    .map((entry) => entry.trim())
    .filter(Boolean);

  const payload = {
    base_url: form.base_url.trim(),
    class_url: form.class_url.trim() || null,
    course_url: form.course_url.trim() || null,
    course_name: form.course_name.trim() || null,
    username: form.username.trim() || null,
    password: form.password || null,
    join_text: form.join_text.trim() || null,
    audio_mode: form.audio_mode,
    headless: form.headless,
    low_resource_mode: form.low_resource_mode,
    force_login: form.force_login,
    cookies_file: form.cookies_file.trim() || null,
    attendance_assist: form.attendance_assist,
    attendance_keywords: keywords,
    attendance_response: form.attendance_response.trim() || null,
    attendance_watch_minutes: Number(form.attendance_watch_minutes),
    attendance_poll_sec: Number(form.attendance_poll_sec),
    attendance_cooldown_sec: Number(form.attendance_cooldown_sec),
  };

  if (!payload.class_url && !payload.course_url && !payload.course_name) {
    throw new Error("Provide at least one target: class URL, course URL, or course name.");
  }

  return payload;
}

function StatPill({ label, value }) {
  return (
    <div className="stat-pill">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function RunTable({ rows }) {
  if (!rows.length) {
    return <p className="muted">No runs yet.</p>;
  }

  return (
    <div className="run-table-wrap">
      <table className="run-table">
        <thead>
          <tr>
            <th>ID</th>
            <th>Status</th>
            <th>Target</th>
            <th>Started</th>
            <th>Finished</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              <td>{row.id}</td>
              <td>
                <span className={`status-chip ${row.status}`}>{row.status}</span>
              </td>
              <td title={row.course_name}>{row.course_name}</td>
              <td>{row.created_at ? new Date(row.created_at).toLocaleString() : "-"}</td>
              <td>{row.finished_at ? new Date(row.finished_at).toLocaleString() : "-"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function AttendanceDashboard({ apiBaseUrl = DEFAULT_API_BASE }) {
  const [form, setForm] = useState(initialForm);
  const [health, setHealth] = useState("checking");
  const [runs, setRuns] = useState([]);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);
  const [lastRunId, setLastRunId] = useState(null);
  const [notificationEnabled, setNotificationEnabled] = useState(
    typeof Notification !== "undefined" && Notification.permission === "granted"
  );
  const runStatusRef = useRef({});
  const notifiedRunIdsRef = useRef(new Set());
  const initializedRunsRef = useRef(false);

  const attendanceEnabled = form.attendance_assist;
  const canSubmit = useMemo(() => !pending, [pending]);

  async function refreshStatus() {
    try {
      const healthResp = await fetch(`${apiBaseUrl}/health`);
      setHealth(healthResp.ok ? "online" : "offline");
    } catch (err) {
      setHealth("offline");
    }

    try {
      const runResp = await fetch(`${apiBaseUrl}/runs?limit=10`);
      if (!runResp.ok) throw new Error("Failed to load runs");
      const data = await runResp.json();
      const nextRuns = Array.isArray(data.runs) ? data.runs : [];
      setRuns(nextRuns);

      if (initializedRunsRef.current && notificationEnabled && typeof Notification !== "undefined") {
        for (const row of nextRuns) {
          const previous = runStatusRef.current[row.id];
          const current = row.status;
          const completed = current === "success" || current === "failed";
          if (
            completed &&
            previous !== current &&
            !notifiedRunIdsRef.current.has(row.id)
          ) {
            new Notification(`LMS Run #${row.id} ${current}`, {
              body: row.course_name || "Join task completed",
            });
            notifiedRunIdsRef.current.add(row.id);
          }
        }
      }

      for (const row of nextRuns) {
        runStatusRef.current[row.id] = row.status;
      }
      if (!initializedRunsRef.current) {
        initializedRunsRef.current = true;
      }
    } catch (err) {
      setRuns([]);
    }
  }

  useEffect(() => {
    refreshStatus();
    const id = setInterval(refreshStatus, 10000);
    return () => clearInterval(id);
  }, [apiBaseUrl]);

  function updateField(name, value) {
    setForm((prev) => ({ ...prev, [name]: value }));
  }

  async function enableNotifications() {
    if (typeof Notification === "undefined") {
      setError("Browser notifications are not supported in this environment.");
      return;
    }
    const permission = await Notification.requestPermission();
    setNotificationEnabled(permission === "granted");
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setResult(null);

    let payload;
    try {
      payload = toPayload(form);
    } catch (err) {
      setError(err.message);
      return;
    }

    setPending(true);
    try {
      const endpoint = form.run_async ? "/join-class-async" : "/join-class";
      const response = await fetch(`${apiBaseUrl}${endpoint}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        const detail = body?.detail || `HTTP ${response.status}`;
        throw new Error(String(detail));
      }
      setLastRunId(body.run_id ?? null);
      if (form.run_async) {
        setResult({
          status: body.status || "queued",
          final_url: "-",
          bbb_client_detected: "-",
          attendance_auto_responses_sent: "-",
        });
      } else {
        setResult(body.result ?? null);
      }
      await refreshStatus();
    } catch (err) {
      setError(err.message || "Join request failed.");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="page-shell">
      <style>{`
        :root {
          --bg: #0b1116;
          --panel: #111b22;
          --panel-elev: #162530;
          --text: #e9f0f4;
          --muted: #9fb2be;
          --ok: #1f9d69;
          --warn: #d97706;
          --bad: #dc2626;
          --line: #264454;
          --accent: #ef7c35;
          --accent-2: #2da8d8;
          --mono: "IBM Plex Mono", "JetBrains Mono", Consolas, monospace;
          --sans: "Space Grotesk", "Avenir Next", "Segoe UI", sans-serif;
        }

        * { box-sizing: border-box; }
        .page-shell {
          min-height: 100vh;
          font-family: var(--sans);
          color: var(--text);
          background:
            radial-gradient(1000px 500px at 90% -10%, rgba(45,168,216,.18), transparent 50%),
            radial-gradient(800px 400px at -10% 10%, rgba(239,124,53,.20), transparent 45%),
            linear-gradient(180deg, #081017 0%, var(--bg) 70%);
          padding: 24px;
        }

        .layout {
          max-width: 1150px;
          margin: 0 auto;
          display: grid;
          gap: 18px;
          grid-template-columns: 1.1fr .9fr;
        }

        .card {
          background: linear-gradient(180deg, rgba(255,255,255,.03), rgba(255,255,255,.01));
          border: 1px solid var(--line);
          border-radius: 18px;
          padding: 18px;
          box-shadow: 0 14px 36px rgba(0,0,0,.28);
          animation: rise .45s ease both;
        }

        .card:nth-child(2) { animation-delay: .08s; }
        .card:nth-child(3) { animation-delay: .12s; }
        .card:nth-child(4) { animation-delay: .16s; }

        @keyframes rise {
          from { opacity: 0; transform: translateY(10px); }
          to { opacity: 1; transform: translateY(0); }
        }

        h1 {
          margin: 0 0 8px;
          font-size: 1.55rem;
          letter-spacing: .2px;
        }

        .subtitle {
          margin: 0;
          color: var(--muted);
          font-size: .95rem;
        }

        .stats {
          display: grid;
          grid-template-columns: repeat(3, minmax(120px, 1fr));
          gap: 10px;
          margin-top: 16px;
        }

        .stat-pill {
          background: var(--panel);
          border: 1px solid var(--line);
          border-radius: 12px;
          padding: 10px 12px;
          display: grid;
          gap: 4px;
        }

        .stat-pill span {
          color: var(--muted);
          font-size: .78rem;
          text-transform: uppercase;
          letter-spacing: .4px;
        }

        .stat-pill strong {
          font-size: .98rem;
          font-family: var(--mono);
        }

        .form-grid {
          display: grid;
          gap: 10px;
          grid-template-columns: repeat(2, minmax(0, 1fr));
        }

        .field {
          display: grid;
          gap: 6px;
        }

        .full {
          grid-column: 1 / -1;
        }

        label {
          font-size: .82rem;
          color: var(--muted);
          text-transform: uppercase;
          letter-spacing: .5px;
        }

        input, select {
          height: 40px;
          border-radius: 10px;
          border: 1px solid var(--line);
          background: var(--panel-elev);
          color: var(--text);
          padding: 0 12px;
          outline: none;
          font-family: var(--sans);
        }

        input:focus, select:focus {
          border-color: var(--accent-2);
          box-shadow: 0 0 0 2px rgba(45,168,216,.18);
        }

        .checkbox-row {
          display: flex;
          gap: 16px;
          flex-wrap: wrap;
          margin-top: 4px;
        }

        .checkbox-row label {
          display: inline-flex;
          align-items: center;
          gap: 8px;
          text-transform: none;
          letter-spacing: 0;
          font-size: .92rem;
          color: var(--text);
        }

        .checkbox-row input {
          width: 16px;
          height: 16px;
        }

        .actions {
          margin-top: 14px;
          display: flex;
          gap: 10px;
          flex-wrap: wrap;
        }

        button {
          border: 0;
          border-radius: 11px;
          font-weight: 700;
          padding: 10px 14px;
          cursor: pointer;
          transition: transform .12s ease, opacity .2s ease;
        }

        button:hover { transform: translateY(-1px); }
        button:disabled { opacity: .6; cursor: not-allowed; transform: none; }

        .primary {
          background: linear-gradient(135deg, var(--accent), #f19746);
          color: #101010;
        }

        .secondary {
          background: #163646;
          color: var(--text);
          border: 1px solid #245067;
        }

        .muted {
          color: var(--muted);
          margin: 0;
        }

        .error-box, .result-box {
          margin-top: 12px;
          border-radius: 12px;
          padding: 10px 12px;
          font-family: var(--mono);
          font-size: .83rem;
          white-space: pre-wrap;
          overflow-wrap: anywhere;
        }

        .error-box {
          border: 1px solid rgba(220,38,38,.45);
          background: rgba(220,38,38,.12);
          color: #fecaca;
        }

        .result-box {
          border: 1px solid rgba(45,168,216,.45);
          background: rgba(45,168,216,.10);
          color: #d6f1ff;
        }

        .run-table-wrap {
          overflow: auto;
          border: 1px solid var(--line);
          border-radius: 12px;
        }

        .run-table {
          width: 100%;
          border-collapse: collapse;
          min-width: 640px;
          font-size: .9rem;
        }

        .run-table th, .run-table td {
          padding: 10px;
          border-bottom: 1px solid #1f3643;
          text-align: left;
          vertical-align: middle;
        }

        .run-table th {
          color: var(--muted);
          font-size: .78rem;
          text-transform: uppercase;
          letter-spacing: .45px;
        }

        .status-chip {
          border-radius: 999px;
          padding: 4px 8px;
          font-size: .78rem;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: .35px;
          border: 1px solid transparent;
        }
        .status-chip.success { color: #c4ffe5; background: rgba(31,157,105,.15); border-color: rgba(31,157,105,.5); }
        .status-chip.failed { color: #ffd4d4; background: rgba(220,38,38,.15); border-color: rgba(220,38,38,.5); }
        .status-chip.running { color: #ffe8ba; background: rgba(217,119,6,.15); border-color: rgba(217,119,6,.5); }

        @media (max-width: 980px) {
          .layout { grid-template-columns: 1fr; }
        }
        @media (max-width: 720px) {
          .page-shell { padding: 14px; }
          .form-grid { grid-template-columns: 1fr; }
          .stats { grid-template-columns: 1fr; }
        }
      `}</style>

      <div className="layout">
        <section className="card full">
          <h1>LMS Join Control</h1>
          <p className="subtitle">
            Connected to <strong>{apiBaseUrl}</strong>. Configure once, run join, then monitor runs.
          </p>
          <div className="stats">
            <StatPill label="Backend" value={health} />
            <StatPill label="Runs Tracked" value={String(runs.length)} />
            <StatPill label="Last Run ID" value={lastRunId ? String(lastRunId) : "-"} />
          </div>
        </section>

        <section className="card">
          <h1>Join Settings</h1>
          <form onSubmit={handleSubmit} className="form-grid">
            <div className="field full">
              <label>Base URL</label>
              <input
                value={form.base_url}
                onChange={(e) => updateField("base_url", e.target.value)}
              />
            </div>

            <div className="field full">
              <label>Class URL (preferred)</label>
              <input
                value={form.class_url}
                onChange={(e) => updateField("class_url", e.target.value)}
                placeholder="https://lms.iiitkottayam.ac.in/mod/bigbluebuttonbn/view.php?id=14908"
              />
            </div>

            <div className="field full">
              <label>Course URL</label>
              <input
                value={form.course_url}
                onChange={(e) => updateField("course_url", e.target.value)}
              />
            </div>

            <div className="field full">
              <label>Course Name (dashboard card text)</label>
              <input
                value={form.course_name}
                onChange={(e) => updateField("course_name", e.target.value)}
              />
            </div>

            <div className="field">
              <label>Username</label>
              <input
                value={form.username}
                onChange={(e) => updateField("username", e.target.value)}
              />
            </div>

            <div className="field">
              <label>Password</label>
              <input
                type="password"
                value={form.password}
                onChange={(e) => updateField("password", e.target.value)}
              />
            </div>

            <div className="field full">
              <label>Cookies File (optional)</label>
              <input
                value={form.cookies_file}
                onChange={(e) => updateField("cookies_file", e.target.value)}
                placeholder="D:\\attendance\\cookies.json"
              />
            </div>

            <div className="field">
              <label>Join Button Text</label>
              <input
                value={form.join_text}
                onChange={(e) => updateField("join_text", e.target.value)}
              />
            </div>

            <div className="field">
              <label>Audio Mode</label>
              <select
                value={form.audio_mode}
                onChange={(e) => updateField("audio_mode", e.target.value)}
              >
                <option value="listen-only">listen-only</option>
                <option value="microphone">microphone</option>
                <option value="none">none</option>
              </select>
            </div>

            <div className="field full checkbox-row">
              <label>
                <input
                  type="checkbox"
                  checked={form.headless}
                  onChange={(e) => updateField("headless", e.target.checked)}
                />
                Headless
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={form.low_resource_mode}
                  onChange={(e) => updateField("low_resource_mode", e.target.checked)}
                />
                Low Resource Mode
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={form.force_login}
                  onChange={(e) => updateField("force_login", e.target.checked)}
                />
                Force Fresh Login
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={form.run_async}
                  onChange={(e) => updateField("run_async", e.target.checked)}
                />
                Run In Background
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={form.attendance_assist}
                  onChange={(e) => updateField("attendance_assist", e.target.checked)}
                />
                Attendance Assist
              </label>
            </div>

            {attendanceEnabled && (
              <>
                <div className="field full">
                  <label>Attendance Keywords (comma separated)</label>
                  <input
                    value={form.attendance_keywords}
                    onChange={(e) => updateField("attendance_keywords", e.target.value)}
                  />
                </div>
                <div className="field full">
                  <label>Attendance Response</label>
                  <input
                    value={form.attendance_response}
                    onChange={(e) => updateField("attendance_response", e.target.value)}
                  />
                </div>
                <div className="field">
                  <label>Watch Minutes</label>
                  <input
                    type="number"
                    min="1"
                    max="360"
                    value={form.attendance_watch_minutes}
                    onChange={(e) => updateField("attendance_watch_minutes", e.target.value)}
                  />
                </div>
                <div className="field">
                  <label>Poll Sec</label>
                  <input
                    type="number"
                    min="3"
                    max="120"
                    value={form.attendance_poll_sec}
                    onChange={(e) => updateField("attendance_poll_sec", e.target.value)}
                  />
                </div>
                <div className="field">
                  <label>Cooldown Sec</label>
                  <input
                    type="number"
                    min="15"
                    max="3600"
                    value={form.attendance_cooldown_sec}
                    onChange={(e) => updateField("attendance_cooldown_sec", e.target.value)}
                  />
                </div>
              </>
            )}

            <div className="actions full">
              <button className="primary" disabled={!canSubmit} type="submit">
                {pending ? "Joining..." : "Join Class"}
              </button>
              <button
                className="secondary"
                type="button"
                onClick={refreshStatus}
                disabled={pending}
              >
                Refresh Runs
              </button>
              <button
                className="secondary"
                type="button"
                onClick={enableNotifications}
                disabled={pending}
              >
                {notificationEnabled ? "Notifications Enabled" : "Enable Notifications"}
              </button>
            </div>
          </form>

          {error ? <div className="error-box">{error}</div> : null}
          {result ? (
            <div className="result-box">
              {JSON.stringify(
                {
                  status: result.status,
                  final_url: result.final_url,
                  bbb_client_detected: result.bbb_client_detected,
                  attendance_auto_responses_sent: result.attendance_auto_responses_sent,
                },
                null,
                2
              )}
            </div>
          ) : null}
        </section>

        <section className="card">
          <h1>Recent Runs</h1>
          <p className="subtitle">Tracks `running`, `success`, and `failed` requests from backend SQLite.</p>
          <RunTable rows={runs} />
        </section>
      </div>
    </div>
  );
}
