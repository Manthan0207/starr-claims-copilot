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

interface Options {
  method?: string;
  body?: unknown;
}

async function send(path: string, options: Options): Promise<Response> {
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
  if (!response.ok) {
    if (response.status === 401 && path !== "/auth/me" && path !== "/auth/login") {
      window.dispatchEvent(new Event("signed-out"));
    }
    throw new ApiError(response.status, readMessage(await readJson(response)));
  }
  return response;
}

async function readJson(response: Response): Promise<unknown> {
  const text = await response.text();
  return text && response.headers.get("content-type")?.includes("json") ? JSON.parse(text) : null;
}

export async function api<T>(path: string, options: Options = {}): Promise<T> {
  return (await readJson(await send(path, options))) as T;
}

/** Read an answer that arrives in parts, with one JSON object on each line. */
export async function apiStream<T>(path: string, body: unknown, onPart: (part: T) => void) {
  const response = await send(path, { method: "POST", body });
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      const lines = (rest + value).split("\n");
      rest = lines.pop()!;
      lines.filter(Boolean).forEach((line) => onPart(JSON.parse(line) as T));
    }
  } catch (caught) {
    throw caught instanceof ApiError ? caught : new ApiError(0, "The connection was lost. Please try again");
  }
}

const MAX_FILE_SIZE = 25 * 1024 * 1024;

const IMAGE_NAME = /\.(jpe?g|png|webp|heic|heif|avif|tiff?|bmp|gif)$/i;

/** Explain why a file cannot be used, or return an empty text. */
export function fileProblem(file: File): string {
  const isReadable = file.type === "application/pdf" || /\.pdf$/i.test(file.name) || IMAGE_NAME.test(file.name);
  if (!isReadable) return `${file.name} is not a PDF or a photo`;
  if (file.size === 0) return `${file.name} is empty`;
  return file.size > MAX_FILE_SIZE ? `${file.name} is larger than 25 MB` : "";
}

/** Send files straight to storage, then return their saved paths. */
export async function uploadFiles(files: File[], onProgress?: (done: number) => void) {
  const problem = files.map(fileProblem).find(Boolean);
  if (problem) throw new ApiError(0, problem);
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
      onProgress?.(++done);
      return { name: file.name, path: target.path };
    }),
  );
}
