// Asking the server (scripts/solo.py). An Error from here has a `code` the page can act on.

const token = document.querySelector('meta[name="token"]').content;

export async function ask(path, body = {}) {
  let response, data;
  try {
    response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Slow-Burn-Token": token },
      body: JSON.stringify(body),
    });
    data = await response.json();
  } catch {
    throw Object.assign(new Error("Slow Burn isn't running any more. Start it again the way you did before, and it opens a new page."),
      { code: "stopped" });
  }
  if (!response.ok) throw Object.assign(new Error(data.error), { code: data.code });
  return data;
}
