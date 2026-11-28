/** Proxies may return plain text or HTML; never expose their body as a JSON error. */
export async function readEducationResponse<T>(
  response: Response,
  translate: (message: string, values?: Record<string, unknown>) => string = (message) => message,
): Promise<T> {
  let data: unknown;
  try {
    data = JSON.parse(await response.text());
  } catch {
    throw new Error(translate(response.ok
      ? "服务返回了无效响应，请重新载入。"
      : "服务暂时没有返回结果。请重新载入以确认保存状态。"));
  }
  if (!response.ok) {
    const detail = data && typeof data === "object" && "detail" in data ? data.detail : null;
    const object = detail && typeof detail === "object" ? detail as {message?: unknown; values?: unknown} : null;
    const message = typeof detail === "string" ? detail : typeof object?.message === "string" ? object.message : "请求未完成，请重试。";
    const values = object?.values && typeof object.values === "object" && !Array.isArray(object.values) ? object.values as Record<string, unknown> : {};
    throw new Error(translate(message, values));
  }
  if (data === null || typeof data !== "object") {
    throw new Error(translate("服务返回了无效响应，请重新载入。"));
  }
  return data as T;
}
