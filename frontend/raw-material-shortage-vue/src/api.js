async function parseJson(
  response
) {

  let data =
    null;

  try {

    data =
      await response.json();

  } catch (_) {

    data =
      null;
  }


  if (!response.ok) {

    throw new Error(
      data?.error
      ||
      data?.message
      ||
      `Request failed: ${response.status}`
    );
  }


  return data;
}


export async function loadPlanningData() {

  const response =
    await fetch(
      "/raw-material-shortage/vue-data",
      {
        credentials:
          "same-origin"
      }
    );


  return parseJson(
    response
  );
}


export async function postExistingAction(
  url,
  formData
) {

  const response =
    await fetch(
      url,
      {
        method:
          "POST",

        body:
          formData,

        credentials:
          "same-origin"
      }
    );


  if (!response.ok) {

    throw new Error(
      `Request failed: ${response.status}`
    );
  }


  return response;
}