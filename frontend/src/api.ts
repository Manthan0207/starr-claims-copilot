export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

function readMessage(body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return "Please check the values you entered";
  return "Something went wrong. Please try again";
}

export async function api<T>(path: string, options: { method?: string; body?: unknown } = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method: options.method ?? "GET",
      headers: options.body === undefined ? undefined : { "Content-Type": "application/json" },
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
  } catch {
    throw new ApiError(0, "Could not reach the server. Check your connection");
  }
  const text = await response.text();
  const body: unknown = text && response.headers.get("content-type")?.includes("json") ? JSON.parse(text) : null;
  if (!response.ok) {
    if (response.status === 401 && path !== "/auth/me" && path !== "/auth/login") {
      window.dispatchEvent(new Event("signed-out"));
    }
    throw new ApiError(response.status, readMessage(body));
  }
  return body as T;
}

/** Send files straight to storage, then return their saved paths. */
export async function uploadFiles(files: File[], onProgress: (done: number) => void) {
  const targets = await api<{ url: string; path: string }[]>("/claims/uploads", {
    method: "POST",
    body: { count: files.length },
  });
  let done = 0;
  return Promise.all(
    files.map(async (file, index) => {
      const target = targets[index]!;
      const response = await fetch(target.url, {
        method: "PUT",
        headers: { "Content-Type": file.type || "application/octet-stream" },
        body: file,
      });
      if (!response.ok) throw new ApiError(response.status, `Could not upload ${file.name}`);
      onProgress(++done);
      return { name: file.name, path: target.path };
    }),
  );
}
