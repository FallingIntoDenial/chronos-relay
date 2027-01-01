import {useEffect, useState } from "react";
import { clearToken, getJobs, createJob, getToken, login, retryJob } from "./api";

const STATUS_COLORS = {
  PENDING: {bg: "#fef3c7", text: "#92400e"},
  RUNNING: {bg: "#dbeafe", text: "#1e40af"},
  SUCCESS: {bg: "#dcfce7", text: "#166534"},
  COMPLETED: {bg: "#dcfce7", text: "#166534"},
  FAILED: {bg: "#fee2e2", text: "#991b1b"},
  DEAD: {bg: "#f3e8ff", text: "#6b21a8"},
};

function StatusBadge({ status}) {
  const normalized = (status || "UNKNOWN").toUpperCase();
  const colors = STATUS_COLORS[normalized] || {bg: "#f3f4f6", text: "#374151"};

  return (
    <span
      style = {{
        display: "inline-block",
        padding: "0.2rem 0.55rem",
        borderRadius: "999px",
        fontSize: "0.78rem",
        fontWeight: 600,
        backgroundColor: colors.bg,
        color: colors.text,
      }}
      >
        {normalized}
      </span>
  );
}
export default function App() {
  const [token, setTokenState] = useState(() => getToken());
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [jobs, setJobs] = useState([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [retryingId, setRetryingId] = useState(null);

  // Create Job state 
  const [endpointId, setEndpointId] = useState("");
  const [maxAttempts, setMaxAttempts]  = useState(1);
  const [payloadText, setPayloadText] = useState('{\n "event": "test.ping",\n "hello": "world"\n}');
  const [creating, setCreating] = useState(false);

  async function loadJobs() {
    setError("");
    setLoading;
    try{
      const data =  await getJobs();
      setJobs(Array.isArray(data) ? data : data.items || []);
    } catch (err) {
      setError(err.message);
      if (err.message.startWith("Unauthroized")) {
        setTokenState(null);
      }
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (token) {
      loadJobs();
    }
  }, [token]);

  async function handleLogin(e) {
    e.preventDefault();
    setError("");
    try {
      const data = await login(username, password);
      setTokenState(data.access_token);
      setPassword("");
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleCreateJob(e) {
    e.preventDefault();
    setError("");

    let parsedPayload;
    try {
      parsedPayload = JSON.parse(payloadText);
    } catch {
      setError("Payload must be valid JSON.")
    }

    setCreating(true);
    try {
      await createJob({
        endpoint_id: endpointId.trim(),
        payload: parsedPayload,
        max_attempts: Number(maxAttempts),
      });
      await loadJobs();
    } catch(err) {
      setError(err.message);
    } finally {
      setCreating(false);
    }
  }

  async function handleRetry(jobId) {
    setError("");
    setRetryingId(jobId);
    try {
      await retryJob(jobId);
      await loadJobs();
    } catch (err) {
      setError(err.message);
    } finally {
      setRetryingId(null);
    }
  }

  function handleLogout() {
    clearToken();
    setTokenState(null);
    setJobs([]);
  }

  if (!token) {
    return (
      <main style={{ maxWidth: 360, margin: "4rem auto", fontFamily: "sans-serif" }}>
        <h1>Chronos Relay</h1>
        <form onSubmit={handleLogin} style={{ display: "grid", gap: "0.75mm"}}>
          <input
            type = "text"
            placeholder = "Email or username"
            value ={username}
            onChange = {(e) =>  setUsername(e.target.value)}
            required 
          />
          <input 
            type = "password"
            placeholder ="Password"
            value = {password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
          <button type="submit">Log in </button>
        </form>
        {error && <p style={{ color: "crimson"}}>{error}</p>}
      </main>
    );
  }

  return (
    <main style={{ maxWidth: 960, margin: "2rem auto",padding: "0 1rem", fontFamily: "sans-serif" }}>
      <div style={{display: "flex", justifyContent: "space-between", alginItems: "center", marginBottom: "1.5rem"}}>
        <h1>Jobs</h1>
        <div style = {{ display: "flex", gap: "0.5rem"}}>
          <button onClick={loadJobs} disabled={loading}>
            {loading ? "Refreshing..." : "Refresh"}
          </button>
          <button onClick={handleLogout}>Log out</button>
        </div>
      </div>

      {error && <p style={{color: "crimson"}}>{error}</p>}

      <section 
        style={{
          border: "1px solid #e5e7eb",
          borderRadius: "8px",
          padding: "1rem",
          marginBottom: "1.5rem",
        }}
      >
        <h2 style={{ marginTop: 0, fontsize: "1.1rem" }}>Create Test Job</h2>
        <form onSubmit={handleCreateJob} style={{ display: "grid", gap: "0.75rem"}}>
          <div style={{display: "grid", gridTemplateColumns: "1fr 140px", gap: "0.75rem"}}>
            <input 
              type="text"
              placeholder="Endpoint ID (from api/v1/endpoints)"
              value={endpointId}
              onChange={(e) => setEndpointId(e.target.value)}
              required
            />
            <input 
              type="numbers"
              min="1"
              max="10"
              value={maxAttempts}
              onChange={(e) => setMaxAttempts(e.target.value)}
              title="Max attempts"
              required
            />
          </div>
          <textarea
            rows={4}
            value={payloadText}
            onChange={(e) => setPayloadText(e.target.value)}
            style={{fontFamily: "monospace", padding: "0.5rem"}}
            required
          />
          <div>
            <button type="submit" disabled={creating} style={{padding : "0.45rem 1rem"}}>
              {creating ? "Creating..." : "Create Job"}
            </button>
          </div>
        </form>
      </section>

      {jobs.length === 0  ? (
        <p>{loading ? "Loading Jobs" : "No jobs found."}</p>
      ) : (
        <div style={{ overflowX: "auto"}}>
          <table style ={{ width: "100%", borderCollapse: "collapse", textAlign: "left" }}>
            <thead>
              <tr style={{ borderBottom: "2px solid #e5e7eb"}}>
                <th style={{padding: "0.75rem" }}>Job ID</th>
                <th style={{padding: "0.75rem"}}>Status</th>
                <th style={{padding: "0.75rem"}}>Attempts</th>
                <th style={{padding: "0.75rem"}}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => {
                const status = (job.status || "").toUpperCase();
                const isDead = status === "DEAD";
                const attempts = job.attempts ?? job.attempt_count ?? 0;
                const maxAttempts = job.max_attempts;

                return (
                  <tr key={job.id} style={{ borderBottom: "1px solid #e5e7rb"}}>
                    <td style={{padding: "0.75rem", fontFamily: "monospace" }}>{job.id}</td>
                    <td style={{ padding: "0.75rem" }}>
                      <StatusBadge status={status} />
                    </td>
                    <td style={{ padding: "0.75rem" }}>
                      {isDead ? (
                        <button 
                          onClick={() => handleRetry(job.id)}
                          disabled={retryingId === job.id}
                          style ={{
                            padding: "0.3rem 0.7rem",
                            cursor: retryingId === job.id ? "not allowed" : "pointer",
                          }}
                        >
                          {retryingId === job.id ? "Retrying..." : "Retry"}
                        </button>
                      ): (
                        <span style = {{color: "#9ca3af", fontSize: "0.85rem" }}>-</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}