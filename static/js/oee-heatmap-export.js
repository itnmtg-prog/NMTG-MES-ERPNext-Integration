(() => {
  "use strict";
  const controls = document.getElementById("oee-heat-export");
  if (!controls) return;

  const font = '"IBM Plex Sans", sans-serif';
  const scale = 2;
  const pad = 24;
  const cellPad = 10;
  const lineHeight = 19;
  const bodyFont = "14px " + font;
  const headerFont = "600 14px " + font;
  const titleFont = "600 24px " + font;
  let targetHeatmap = null;
  let previousFocus = null;
  let busy = false;

  function snapshot(wrapper) {
    const host = wrapper.closest("#sc-day, #sc-night");
    const shift = host.id === "sc-night" ? "Night" : "Day";
    const operator = document.querySelector('#oee-heat-view-v1 [data-view="operator"][aria-pressed="true"]');
    const view = operator ? "Operator" : "Machine";
    const table = wrapper.querySelector("table");
    if (!table?.tBodies[0]?.rows.length || !controls.dataset.context) {
      throw new Error("No heatmap data is available for this selection.");
    }
    const { from, to, filters } = JSON.parse(controls.dataset.context);
    const filterText = filters.map(([key, value]) =>
      key[0].toUpperCase() + key.slice(1) + ": " + value
    ).join("   ?   ");

    return {
      title: view + " Performance Heatmap",
      view,
      shift,
      from,
      to,
      context: [
        from + " to " + to + "   ?   " + shift + " Shift",
        filterText,
        document.getElementById(host.id + "-sub")?.textContent.trim() || "",
      ].filter(Boolean),
      rows: Array.from(table.rows, (row) => ({
        background: getComputedStyle(row).backgroundColor,
        cells: Array.from(row.cells, (cell) => {
          const style = getComputedStyle(cell);
          return {
            text: cell.textContent.trim().replace(/\s+/g, " "),
            background: style.backgroundColor,
            color: style.color,
            align: ["center", "right"].includes(style.textAlign) ? style.textAlign : "left",
          };
        }),
      })),
      legend: Array.from(wrapper.nextElementSibling?.children || [])
        .slice(0, 2).map((item) => item.textContent.trim()),
    };
  }

  function wrap(ctx, text, width) {
    const lines = [];
    let line = "";
    for (const word of text.split(/\s+/)) {
      const candidate = line ? line + " " + word : word;
      if (ctx.measureText(candidate).width <= width) {
        line = candidate;
        continue;
      }
      if (line) lines.push(line);
      line = "";
      for (const character of word) {
        if (line && ctx.measureText(line + character).width > width) {
          lines.push(line);
          line = "";
        }
        line += character;
      }
    }
    return [...lines, line];
  }

  async function renderPng(chart) {
    if (document.fonts) {
      await Promise.all([bodyFont, headerFont, titleFont].map((face) =>
        document.fonts.load(face).catch(() => [])
      ));
    }

    const canvas = document.createElement("canvas");
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("This browser cannot render the heatmap image.");

    ctx.font = headerFont;
    const widths = chart.rows[0].cells.map((cell) => Math.ceil(ctx.measureText(cell.text).width) + 2 * cellPad);
    ctx.font = bodyFont;
    for (const row of chart.rows.slice(1)) {
      row.cells.forEach((cell, index) => {
        const required = Math.ceil(ctx.measureText(cell.text).width) + 2 * cellPad;
        widths[index] = Math.max(widths[index], Math.min(required, 290));
      });
    }

    const tableWidth = widths.reduce((sum, width) => sum + width, 0);
    const width = Math.max(780, tableWidth) + 2 * pad;
    const contentWidth = width - 2 * pad;
    const context = chart.context.flatMap((text) => wrap(ctx, text, contentWidth));
    const legend = chart.legend.flatMap((text) => wrap(ctx, text, contentWidth));
    const rows = chart.rows.map((row, index) => {
      ctx.font = index === 0 ? headerFont : bodyFont;
      const cells = row.cells.map((cell, column) => ({
        ...cell, lines: wrap(ctx, cell.text, widths[column] - 2 * cellPad),
      }));
      return { background: row.background, cells, height: 2 * cellPad + lineHeight * Math.max(...cells.map((cell) => cell.lines.length)) };
    });

    const tableY = pad + 35 + context.length * lineHeight + 14;
    const height = tableY + rows.reduce((sum, row) => sum + row.height, 0)
      + 14 + legend.length * lineHeight + pad;
    if (Math.max(width, height) * scale > 16384 || width * height * scale ** 2 > 64000000) {
      throw new Error("The heatmap is too large to export in this browser. Narrow the filters and try again.");
    }

    canvas.width = width * scale;
    canvas.height = height * scale;
    ctx.scale(scale, scale);
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, width, height);
    ctx.textBaseline = "top";
    ctx.fillStyle = "#203238";
    ctx.font = titleFont;
    ctx.fillText(chart.title, pad, pad);
    ctx.font = bodyFont;
    ctx.fillStyle = "#425660";
    context.forEach((text, i) => ctx.fillText(text, pad, pad + 35 + i * lineHeight));

    let y = tableY;
    rows.forEach((row, index) => {
      ctx.font = index === 0 ? headerFont : bodyFont;
      ctx.fillStyle = row.background;
      ctx.fillRect(pad, y, tableWidth, row.height);
      let x = pad;
      row.cells.forEach((cell, column) => {
        const columnWidth = widths[column];
        ctx.fillStyle = cell.background;
        ctx.fillRect(x, y, columnWidth, row.height);
        ctx.fillStyle = cell.color;
        ctx.textAlign = cell.align;
        let textX = x + cellPad;
        if (cell.align === "right") textX = x + columnWidth - cellPad;
        if (cell.align === "center") textX = x + columnWidth / 2;
        cell.lines.forEach((text, i) => ctx.fillText(text, textX, y + cellPad + i * lineHeight));
        x += columnWidth;
      });
      ctx.fillStyle = "#e9edf0";
      ctx.fillRect(pad, y + row.height - 1, tableWidth, 1);
      y += row.height;
    });

    ctx.textAlign = "left";
    ctx.font = bodyFont;
    ctx.fillStyle = "#425660";
    legend.forEach((text, i) => ctx.fillText(text, pad, y + 14 + i * lineHeight));

    return new Promise((resolve, reject) => {
      canvas.toBlob((blob) => {
        if (blob) resolve(blob);
        else reject(new Error("The browser could not create a PNG."));
      }, "image/png");
    });
  }

  function download(blob, chart) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    const dates = chart.from === chart.to ? chart.from : chart.from + "_to_" + chart.to;
    link.download = ["JMS", chart.view, "Performance", dates, chart.shift].join("_") + ".png";
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }

  function closeMenu(restoreFocus = false) {
    if (controls.hidden) return;
    controls.hidden = true;
    targetHeatmap = null;
    if (restoreFocus && previousFocus?.isConnected) previousFocus.focus({ preventScroll: true });
    previousFocus = null;
  }

  document.addEventListener("contextmenu", (event) => {
    const heatmap = event.target.closest("#sc-day .oee-heatmap-v1, #sc-night .oee-heatmap-v1");
    if (!heatmap) {
      closeMenu();
      return;
    }
    event.preventDefault();
    if (busy) return;

    if (controls.hidden) previousFocus = document.activeElement;
    targetHeatmap = heatmap;
    controls.hidden = false;
    const margin = 6;
    controls.style.left = Math.max(margin, Math.min(event.clientX,
      document.documentElement.clientWidth - controls.offsetWidth - margin)) + "px";
    controls.style.top = Math.max(margin, Math.min(event.clientY,
      document.documentElement.clientHeight - controls.offsetHeight - margin)) + "px";
    controls.querySelector("button").focus({ preventScroll: true });
  });

  document.addEventListener("pointerdown", (event) => {
    if (!controls.contains(event.target)) closeMenu();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !controls.hidden) {
      event.preventDefault();
      closeMenu(true);
    }
  });
  window.addEventListener("resize", () => closeMenu());

  controls.addEventListener("click", async (event) => {
    const action = event.target.closest("button[data-export]")?.dataset.export;
    if (!action || busy || !targetHeatmap) return;
    const heatmap = targetHeatmap;
    closeMenu(true);
    if (!heatmap.isConnected) return;

    const copy = action === "copy";
    busy = true;
    try {
      if (copy && !window.isSecureContext) {
        throw new Error("Copy Image requires HTTPS or localhost. Use Download Image on this HTTP page.");
      }
      if (copy && (!navigator.clipboard?.write || !window.ClipboardItem)) {
        throw new Error("Image clipboard access is unavailable in this browser. Use Download Image instead.");
      }
      const chart = snapshot(heatmap);
      const png = renderPng(chart);
      if (copy) {
        // Start the write during the click gesture, before waiting for the canvas.
        const write = navigator.clipboard.write([
          new ClipboardItem({ "image/png": png }),
        ]).catch(() => {
          throw new Error("Could not copy the image. Check clipboard permissions or use Download Image.");
        });
        await Promise.all([png, write]);
      } else {
        download(await png, chart);
      }
      window.ERP.toast(copy ? "Heatmap copied to clipboard." : "Heatmap PNG downloaded.", "success");
    } catch (error) {
      window.ERP.toast(error.message || "Could not export the heatmap image.", "error");
    } finally {
      busy = false;
    }
  });
})();
