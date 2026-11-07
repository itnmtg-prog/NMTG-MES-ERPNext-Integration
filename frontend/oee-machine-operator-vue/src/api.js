/*
 * api.js
 *
 * Every server call the Vue operator page makes lives here, so
 * a component never writes a URL and an endpoint change is one
 * edit. Errors are thrown, never swallowed, so a component can
 * show the server's own message.
 */

const JSON_HEADERS = {
  "Content-Type": "application/json"
};

async function readOrThrow(response) {
  let data = {};

  try {
    data = await response.json();
  } catch (_) {
    data = {};
  }

  if (!response.ok || data.success === false) {
    throw new Error(
      data.error
      || data.message
      || ("Request failed with status " + response.status)
    );
  }

  return data;
}

async function get(url) {
  const response = await fetch(url, {
    cache: "no-store",
    credentials: "same-origin"
  });

  return readOrThrow(response);
}

async function post(url, body) {
  const response = await fetch(url, {
    method: "POST",
    headers: JSON_HEADERS,
    credentials: "same-origin",
    body: JSON.stringify(body || {})
  });

  return readOrThrow(response);
}

export const api = {

  lossMaster() {
    return get("/api/oee-machine/loss-master");
  },

  activeRun(machineId) {
    return get(
      "/api/oee-machine/active-run/" + Number(machineId)
    );
  },

  runLosses(runId) {
    return get(
      "/api/oee-machine/run/" + Number(runId) + "/losses"
    );
  },

  saveRunLosses(runId, losses) {
    return post(
      "/api/oee-machine/run/" + Number(runId) + "/losses",
      { losses: losses }
    );
  },

  processOptions(jobCardNo) {
    return get(
      "/api/oee-machine/process-change-options?job_card_no="
      + encodeURIComponent(jobCardNo)
    );
  },

  jobCard(jobCardNo) {
    return get(
      "/api/quality_check/fetch/"
      + encodeURIComponent(jobCardNo)
    );
  },

  outsideJobCard(jobCardNo) {
    return get(
      "/api/oee-machine/external-jc/lookup?job_card_no="
      + encodeURIComponent(jobCardNo)
    );
  },

  startRun(payload) {
    return post("/api/oee-machine/start-run", payload);
  },

  startRunOeeOnly(payload) {
    return post(
      "/api/oee-machine/start-run-oee-only",
      payload
    );
  },

  startRunOutside(payload) {
    return post(
      "/api/oee-machine/external-jc/start-run",
      payload
    );
  }

};