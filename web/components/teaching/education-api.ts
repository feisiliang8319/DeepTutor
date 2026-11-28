
import { t } from "@/components/teaching/teaching-i18n";
import { readEducationResponse } from "@/lib/education-response";
export async function education<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/edu/${path}`, {credentials:"same-origin", ...init});
  return readEducationResponse<T>(response, t);
}
export type Person = { id:string; display_name:string };
export type Course = { course_version_id:string; title:string };
