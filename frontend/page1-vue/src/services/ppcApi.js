async function jsonRequest(
  url,
  options = {}
) {

  const response =
    await fetch(
      url,
      options
    );


  let data = null;


  try {

    data =
      await response.json();

  } catch (_) {

    data = null;
  }


  if (
    !response.ok
  ) {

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


export async function fetchProcessDefaults() {

  return jsonRequest(
    "/api/process_default_days"
  );
}


export async function searchCustomers(
  query
) {

  const response =
    await fetch(
      "/api/customer-search?q="
      +
      encodeURIComponent(
        query
      )
    );


  if (!response.ok) {

    throw new Error(
      "Unable to search customers."
    );
  }


  return response.json();
}


export async function searchItems(
  query
) {

  return jsonRequest(
    "/api/items?q="
    +
    encodeURIComponent(
      query
    )
  );
}


export async function fetchBomChildren(
  parentCode
) {

  return jsonRequest(
    "/api/bom/children/"
    +
    encodeURIComponent(
      parentCode
    )
  );
}


export async function createJobCard(
  payload
) {

  return jsonRequest(
    "/api/job_card",
    {
      method:
        "POST",

      headers: {
        "Content-Type":
          "application/json"
      },

      body:
        JSON.stringify(
          payload
        )
    }
  );
}


export async function createBulkJobCards(
  payload
) {

  return jsonRequest(
    "/api/job_card/bulk_create",
    {
      method:
        "POST",

      headers: {
        "Content-Type":
          "application/json"
      },

      body:
        JSON.stringify(
          payload
        )
    }
  );
}