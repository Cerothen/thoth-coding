import { startJob, type Job } from '../app/api';
import { failed } from './notify';

type Open = (kind: string, id: string | null, onSaved?: (id: string) => void) => void;
const titles = new Map<string, string>();
/** What a job is called, for its window. */
export const jobTitle = (id: string) => titles.get(id) ?? id;
/** Shows a running job. `open`: useEditor().open, or swap to put it in the place of the window on top. */
export function showJob(open: Open, job: Job, whenDone?: () => void) {
  titles.set(job.id, job.title);
  open('job', job.id, whenDone);
}
/** Starts a thoth command and shows it. */
export async function runJob(open: Open, body: { action: string } & Record<string, unknown>, whenDone?: () => void) {
  try { showJob(open, await startJob(body), whenDone); return true; } catch (e) { failed(e); return false; }
}
