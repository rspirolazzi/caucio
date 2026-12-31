// node --test automation/n8n/channels/channels.test.js
//
// Each fixture has a notice as it reaches the workflow and what is expected of it: `expected` can be
// only a part, `absent` is what must not be there, and `invalid` is why the notice is not accepted.
const assert = require("node:assert/strict");
const { readdirSync, readFileSync } = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");

const read = (...parts) => readFileSync(path.join(__dirname, ...parts), "utf8");
// The same as the workflow does: there it is only text.
const load = (channel) => new Function(`${read(channel, "normalize.js")}\nreturn normalize;`)();
// What is sent: without the properties that are undefined.
const sent = (value) => JSON.parse(JSON.stringify(value));

for (const channel of ["rappi", "pedidosya"]) {
  const normalize = load(channel);
  const settings = JSON.parse(read(channel, "settings.json"));
  const names = readdirSync(path.join(__dirname, channel, "fixtures"));
  const fixtures = Object.fromEntries(names.map((name) => [name, JSON.parse(read(channel, "fixtures", name))]));

  for (const [name, { about, notice, expected, absent = [], invalid }] of Object.entries(fixtures)) {
    test(`${channel}/${name}: ${about}`, () => {
      const { valid, order, ...rest } = sent(normalize(notice, settings));
      if (invalid) {
        assert.deepEqual({ valid, order, ...rest }, { valid: false, order: undefined, ...invalid });
        return;
      }
      assert.equal(valid, true);
      if (name === "published-order.json") assert.deepEqual(order, expected);
      assert.partialDeepStrictEqual(order, expected);
      for (const field of absent) {
        assert.equal(field.split(".").reduce((value, key) => value?.[key], order), undefined, field);
      }
    });
  }

  test(`${channel}: every documented state has a fixture`, () => {
    const seen = new Set(Object.values(fixtures).map(({ notice }) => notice.event ?? notice.status));
    // These are only answers to a question. No notice has them.
    const asked = ["SENT", "REJECTED", "TIMEOUT"];
    const missing = Object.keys(settings.status_map).filter((state) => !seen.has(state) && !asked.includes(state));
    assert.deepEqual(missing, []);
  });

  test(`${channel}: something without a form is not accepted, and does not fail`, () => {
    for (const notice of [null, undefined, [], "x", {}, { event: "new_order", event_id: "1" }, { order_id: {}, status: "RECEIVED" }]) {
      assert.equal(normalize(notice, settings).valid, false);
    }
  });
}

test("the time to answer can be turned off, or used in PedidosYa", () => {
  const order = (channel, minutes) => {
    const settings = { ...JSON.parse(read(channel, "settings.json")), answer_minutes: minutes };
    const { notice } = JSON.parse(read(channel, "fixtures", "published-order.json"));
    return load(channel)(notice, settings).order.respond_by;
  };
  assert.equal(order("rappi", 0), undefined);
  assert.equal(order("pedidosya", 5), "2024-09-30T10:05:36.947Z");
});
