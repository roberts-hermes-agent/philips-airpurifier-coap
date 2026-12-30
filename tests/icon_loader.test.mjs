import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { runInNewContext } from "node:vm";

const loader = readFileSync(
  new URL("../custom_components/philips_airpurifier_coap/main.js", import.meta.url),
  "utf8",
);

function startLoader(paths = []) {
  const otherIcons = { getIcon: () => ({ path: "M1 1", secondaryPath: "M2 2" }) };
  const window = { customIcons: { other: otherIcons } };
  const fetchCalls = [];
  class HaIcon {
    async _setCustomPath() {}
  }
  class HaSvgIcon {}
  const originalSetCustomPath = HaIcon.prototype._setCustomPath;

  runInNewContext(loader, {
    window,
    customElements: {
      whenDefined: async () => {},
      get: (name) => (name === "ha-icon" ? HaIcon : HaSvgIcon),
    },
    fetch: async (url) => {
      fetchCalls.push(url);
      return { ok: true, text: async () => "<svg></svg>" };
    },
    DOMParser: class {
      parseFromString() {
        return {
          querySelector: () => ({
            attributes: [],
            getAttribute: () => "0 0 24 24",
            getElementsByTagName: () => [],
          }),
          querySelectorAll: () => paths,
        };
      }
    },
  });

  return { window, otherIcons, fetchCalls, HaIcon, HaSvgIcon, originalSetCustomPath };
}

function svgPath(cssClass, path) {
  return { classList: cssClass ? [cssClass] : [], getAttribute: () => path };
}

test("preserves Home Assistant's renderer and the other duotone icon set", async () => {
  const { window, otherIcons, HaIcon, HaSvgIcon, originalSetCustomPath } = startLoader();
  await Promise.resolve();
  assert.equal(window.customIcons.other, otherIcons);
  assert.equal(HaIcon.prototype._setCustomPath, originalSetCustomPath);
  assert.equal(HaSvgIcon.prototype.setPaths, undefined);
  assert.equal(HaSvgIcon.prototype.clearPaths, undefined);
});

test("returns native primary and secondary paths and ignores the legacy suffix", async () => {
  const { window, fetchCalls } = startLoader([
    svgPath("fa-primary", "M1 1"),
    svgPath("fa-secondary", "M2 2"),
    svgPath("secondary", "M3 3"),
  ]);
  const result = await window.customIcons.pap.getIcon("duotone#fullcolor");
  assert.equal(result.path, "M1 1");
  assert.equal(result.secondaryPath, "M2 2M3 3");
  assert.equal(result.viewBox, "0 0 24 24");
  await window.customIcons.pap.getIcon("duotone");
  assert.deepEqual(fetchCalls, ["/philips_airpurifier_coap/icons/pap/duotone.svg"]);
});

test("still combines the paths of a plain Philips SVG", async () => {
  const { window } = startLoader([svgPath("", "M1 1"), svgPath("", "M2 2")]);
  const result = await window.customIcons.pap.getIcon("power_button");
  assert.equal(result.path, "M1 1M2 2");
  assert.equal(result.secondaryPath, undefined);
});
