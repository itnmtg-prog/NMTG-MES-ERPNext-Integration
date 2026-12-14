import assert from "node:assert/strict";
import { cellKey, cleanLayout, cleanRule, orderedKeys, ruleMatches } from "../static/js/purchase_planning_layout.mjs";

const fields = ["col-material", "col-shortage", "col-stock"];
const first = JSON.stringify(["EN9", "Kg"]);
const second = JSON.stringify(["EN9", "Nos"]);
const cell = cellKey(first, "col-stock");
const layout = cleanLayout({
    widths: { "col-stock": 190, fake: 200 },
    heights: { [first]: 31, [second]: 275 },
    rowHeight: 44,
    hidden: ["col-material", "col-material", "fake"],
    frozen: ["col-stock"],
    rows: [second, first],
    formats: { cells: { [cell]: { fontSize: "80", color: "#ffffff", fontStyle: "italic", position: "absolute" } } }
}, fields);

assert.deepEqual(layout.widths, { "col-stock": 190 });
assert.deepEqual(layout.heights, { [first]: 32, [second]: 250 });
assert.deepEqual(layout.hidden, ["col-material"]);
assert.deepEqual(layout.frozen, ["col-stock"]);
assert.deepEqual(layout.rows, [second, first]);
assert.deepEqual(layout.formats.cells[cell], { fontSize: "32", color: "#ffffff", fontStyle: "italic" });
assert.deepEqual(orderedKeys(["col-stock", "not-a-column"], fields), ["col-stock", "col-material", "col-shortage"]);
assert.equal(ruleMatches(cleanRule({ field: "col-stock", match: "gt", value: "10", color: "#fff2a8" }, fields), "1,020.5"), true);
assert.equal(ruleMatches({ match: "gt", value: "0" }, "—"), false);
assert.equal(ruleMatches({ match: "blank" }, "Add remark"), true);
assert.equal(ruleMatches({ match: "contains", value: "en9" }, "Round Bar EN9"), true);
assert.equal(cleanRule({ field: "col-stock", match: "gt", value: "not a number", color: "#ffffff" }, fields), null);
assert.deepEqual(cleanLayout(JSON.parse(JSON.stringify(layout)), fields), layout);
console.log("PASS Purchase Planning layout round-trip, stable identities, height limits, safe formatting and conditional matching.");

