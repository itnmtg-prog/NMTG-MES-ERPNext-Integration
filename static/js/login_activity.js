// LOGIN_ACTIVITY_DISTINCT_USERS_JS_SERVER_V3

(function () {
  "use strict";

  const body =
    document.getElementById(
      "login-activity-users-body"
    );

  const detailBody =
    document.getElementById(
      "login-activity-detail-body"
    );

  const search =
    document.getElementById(
      "login-activity-search"
    );

  const fromDate =
    document.getElementById(
      "login-activity-from-date"
    );

  const toDate =
    document.getElementById(
      "login-activity-to-date"
    );

  const clearDates =
    document.getElementById(
      "login-activity-clear-dates"
    );

  const exportAllButton =
    document.getElementById(
      "login-activity-export-all"
    );

  const exportUserButton =
    document.getElementById(
      "login-activity-export-user"
    );

  const modal =
    document.getElementById(
      "login-activity-modal"
    );

  const modalTitle =
    document.getElementById(
      "login-activity-modal-title"
    );

  const modalSubtitle =
    document.getElementById(
      "login-activity-modal-subtitle"
    );


  let users = [];
  let activeUserId = null;


  function roleLabel(role) {

    if (role === "plant_head") {
      return "Plant Head";
    }

    return String(role || "")
      .replaceAll("_", " ")
      .replace(
        /\b\w/g,
        function (match) {
          return match.toUpperCase();
        }
      );
  }


  function activityDateParams() {

    const params =
      new URLSearchParams();

    if (fromDate?.value) {
      params.set(
        "from_date",
        fromDate.value
      );
    }

    if (toDate?.value) {
      params.set(
        "to_date",
        toDate.value
      );
    }

    return params;
  }


  function makeCell(
    value,
    className
  ) {

    const td =
      document.createElement("td");

    td.textContent =
      value ?? "-";

    if (className) {
      td.className =
        className;
    }

    return td;
  }


  function renderUsers() {

    body.innerHTML = "";

    const query =
      String(
        search?.value || ""
      )
      .trim()
      .toLowerCase();


    const filtered =
      users.filter(
        function (user) {

          if (!query) {
            return true;
          }

          return [
            user.username,
            user.full_name,
            roleLabel(user.role),
          ]
          .join(" ")
          .toLowerCase()
          .includes(query);
        }
      );


    if (!filtered.length) {

      const tr =
        document.createElement("tr");

      const td =
        document.createElement("td");

      td.colSpan = 7;

      td.className =
        "login-activity-empty";

      td.textContent =
        "No login activity users found.";

      tr.appendChild(td);
      body.appendChild(tr);

      return;
    }


    filtered.forEach(
      function (user) {

        const tr =
          document.createElement("tr");


        tr.appendChild(
          makeCell(
            user.username
          )
        );

        tr.appendChild(
          makeCell(
            user.full_name || "-"
          )
        );

        tr.appendChild(
          makeCell(
            roleLabel(user.role)
          )
        );


        tr.appendChild(
          makeCell(
            user.last_login_display
          )
        );

        tr.appendChild(
          makeCell(
            user.login_count ?? 0,
            "login-activity-count"
          )
        );


        const statusTd =
          document.createElement("td");

        const status =
          document.createElement("span");

        const online =
          user.login_status === "Online";

        status.textContent =
          online
            ? "Online"
            : "Offline";

        status.className =
          online
            ? "login-activity-login-online"
            : "login-activity-login-offline";

        statusTd.appendChild(status);

        tr.appendChild(statusTd);


        const actionTd =
          document.createElement("td");

        const button =
          document.createElement("button");

        button.type = "button";

        button.className =
          "login-activity-btn";

        button.textContent =
          "View Activity";

        button.addEventListener(
          "click",
          function () {
            openActivity(
              user.id
            );
          }
        );

        actionTd.appendChild(button);

        tr.appendChild(actionTd);

        body.appendChild(tr);
      }
    );
  }


  async function loadUsers() {

    body.innerHTML =
      '<tr><td colspan="7" class="login-activity-empty">Loading...</td></tr>';

    try {

      const params =
        activityDateParams();

      const query =
        params.toString();

      const response =
        await fetch(
          "/api/login-activity/users"
          + (
            query
              ? "?" + query
              : ""
          ),
          {
            credentials:
              "same-origin",
          }
        );

      const data =
        await response.json();

      if (
        !response.ok
        || !data.success
      ) {
        throw new Error(
          data.error
          || "Unable to load users."
        );
      }

      users =
        data.users || [];

      renderUsers();

    } catch (error) {

      body.innerHTML =
        '<tr><td colspan="7" class="login-activity-empty">'
        + (
          error.message
          || "Unable to load users."
        )
        + '</td></tr>';
    }
  }


  function statusClass(status) {

    if (status === "Active") {
      return (
        "login-status "
        + "login-status-active"
      );
    }

    if (status === "Logged Out") {
      return (
        "login-status "
        + "login-status-logged-out"
      );
    }

    return (
      "login-status "
      + "login-status-session-ended"
    );
  }


  async function openActivity(userId) {

    activeUserId = userId;

    modal.hidden = false;

    detailBody.innerHTML =
      '<tr><td colspan="6" class="login-activity-empty">Loading...</td></tr>';


    try {

      const params =
        activityDateParams();

      const query =
        params.toString();

      const response =
        await fetch(
          "/api/login-activity/users/"
          + encodeURIComponent(userId)
          + (
            query
              ? "?" + query
              : ""
          ),
          {
            credentials:
              "same-origin",
          }
        );

      const data =
        await response.json();

      if (
        !response.ok
        || !data.success
      ) {
        throw new Error(
          data.error
          || "Unable to load activity."
        );
      }


      modalTitle.textContent =
        data.user.username
        + " - Login Activity";


      modalSubtitle.textContent =
        (
          data.user.full_name
          || data.user.username
        )
        + " | "
        + roleLabel(
            data.user.role
          );


      detailBody.innerHTML = "";


      if (
        !data.activities
        || !data.activities.length
      ) {

        detailBody.innerHTML =
          '<tr><td colspan="6" class="login-activity-empty">'
          + 'No login activity recorded for this user.'
          + '</td></tr>';

        return;
      }


      data.activities.forEach(
        function (activity) {

          const tr =
            document.createElement("tr");

          tr.appendChild(
            makeCell(
              activity.device_name
            )
          );

          tr.appendChild(
            makeCell(
              activity.ip_address
            )
          );

          tr.appendChild(
            makeCell(
              activity.login_at_display
            )
          );

          tr.appendChild(
            makeCell(
              activity.last_seen_display
            )
          );

          tr.appendChild(
            makeCell(
              activity.logout_at_display
            )
          );


          const statusTd =
            document.createElement("td");

          const status =
            document.createElement("span");

          status.textContent =
            activity.status;

          status.className =
            statusClass(
              activity.status
            );

          statusTd.appendChild(status);

          tr.appendChild(statusTd);

          detailBody.appendChild(tr);
        }
      );

    } catch (error) {

      detailBody.innerHTML =
        '<tr><td colspan="6" class="login-activity-empty">'
        + (
          error.message
          || "Unable to load activity."
        )
        + '</td></tr>';
    }
  }


  function closeActivity() {

    modal.hidden = true;
    activeUserId = null;
  }


  function buildExcelUrl(
    userId
  ) {

    const params =
      activityDateParams();

    if (userId) {

      params.set(
        "user_id",
        userId
      );

    } else {

      const value =
        String(
          search?.value || ""
        ).trim();

      if (value) {
        params.set(
          "search",
          value
        );
      }
    }

    const query =
      params.toString();

    return (
      "/api/login-activity/export-excel"
      + (
        query
          ? "?" + query
          : ""
      )
    );
  }


  if (search) {
    search.addEventListener(
      "input",
      renderUsers
    );
  }


  if (fromDate) {
    fromDate.addEventListener(
      "change",
      loadUsers
    );
  }


  if (toDate) {
    toDate.addEventListener(
      "change",
      loadUsers
    );
  }


  if (clearDates) {

    clearDates.addEventListener(
      "click",
      function () {

        if (fromDate) {
          fromDate.value = "";
        }

        if (toDate) {
          toDate.value = "";
        }

        loadUsers();
      }
    );
  }


  if (exportAllButton) {

    exportAllButton.addEventListener(
      "click",
      function () {

        window.location.href =
          buildExcelUrl(
            null
          );
      }
    );
  }


  if (exportUserButton) {

    exportUserButton.addEventListener(
      "click",
      function () {

        if (!activeUserId) {
          return;
        }

        window.location.href =
          buildExcelUrl(
            activeUserId
          );
      }
    );
  }


  document
    .querySelectorAll(
      "[data-close-login-activity]"
    )
    .forEach(
      function (element) {

        element.addEventListener(
          "click",
          closeActivity
        );
      }
    );


  document.addEventListener(
    "keydown",
    function (event) {

      if (
        event.key === "Escape"
        && modal
        && !modal.hidden
      ) {
        closeActivity();
      }
    }
  );


  loadUsers();

})();
