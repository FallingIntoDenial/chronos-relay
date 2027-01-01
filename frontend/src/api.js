const API_URL = import.meta.env.VITE_API_URL || "http://localhost:8000";
const TOKEN_KEY = "chronos_access_token";

export function getToken() {
    return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token) {
    if (token) {
        localStorage.setItem(TOKEN_KEY, token);
    } else {
        localStorage.removeItem(TOKEN_KEY);
    }
}

export function clearToken() {
    localStorage.removeItem(TOKEN_KEY);
}

async function apiRequest(path, options = {}) {
    const token = getToken();
    const headers = {
        ...(options.headers || {})
    };

    // Only set JSON content-type if we aren't sending form data 
    if (options.body && !(options.body instanceof FormData) && !(options.body instanceof URLSearchParams)) {
        headers["Content-Type"] = headers["Content-Type"] || "application/json";
    }

    if (token) {
        headers["Authorization"] = `Bearer ${token}`;
    }

    const response = await fetch(`${API_URL}${path}`, {
        ...options,
        headers,
    });

    if (response.status === 401) {
        clearToken();
        throw new Error("Unauthorized - please log in again.");
    }
    if (!response.ok) {
        let message = `Request failed (${response.status})`;
        try {
            const errorData = await response.json();
            if (typeof errorData.detail === "string") {
                message = errorData.detail; 
            } else if (Array.isArray(errorData.detail)) {
                message = errorData.detail.map((e) => e.msg || JSON.stringify(e)).join(", ");
            }
        } catch {
            // Response body wasn't JSON; keep fallback message 
        }
        throw new Error(message);
    }   
    
    if (response.status === 204) return null;
    return response.json();
}

// --- Auth ---
// If your Fastapi login route uses OAuth2PasswordRequestForm, keep URLSearchParams.
// If it expects JSON ({ email, password}), swap to JSON.stringify(...) below.
export async function login(email, password ) {
    const data = await apiRequest("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password}),
    });

    setToken(data.access_token);
    return data;
}

// --- Jobs ---
export function getJobs() {
    return apiRequest("/api/v1/jobs");
}

export function retryJob(jobId) {
    return apiRequest(`/api/v1/jobs/${jobId}/retry`, {
        method: "POST",
    });
}

export function createJob(jobData) {
    return apiRequest("/api/v1/jobs", {
        method: "POST",
        body: JSON.stringify(jobData),
    });
}