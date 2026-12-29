import assert from "node:assert/strict";
import { test } from "node:test";
import { DEFAULT_LAYOUT, normalizeLayout, effectiveLayout } from "./layoutPreferences.js";

test("defaults and corrupt storage values are recovered", () => {
  assert.deepEqual(normalizeLayout(null), DEFAULT_LAYOUT);
  assert.deepEqual(normalizeLayout({sidebarWidth: "wide", chatWidth: Infinity, sidebarHidden: "true", navHeight: null}), DEFAULT_LAYOUT);
});
test("saved values are bounded, including unusually large or negative dimensions", () => {
  const p = normalizeLayout({sidebarWidth: 9999, navHeight: -20, chatWidth: -2, composerHeight: 900, pageWidth: 9999, messageFont: 1, sidebarHidden: true});
  assert.deepEqual(p, {sidebarWidth:480,navHeight:80,chatWidth:320,composerHeight:280,pageWidth:2400,messageFont:13,sidebarHidden:true});
});
test("narrow desktop protects remaining content and remembers preferred wide dimensions", () => {
  const p = normalizeLayout({...DEFAULT_LAYOUT, sidebarWidth:480,chatWidth:1600,navHeight:600,composerHeight:280});
  const small = effectiveLayout(p, 800, 550);
  assert.equal(small.sidebarWidth, 300);
  assert.equal(small.mainWidth, 500);
  assert.equal(small.chatWidth, 450);
  assert.equal(small.navHeight, 270);
  const large = effectiveLayout(p, 2200, 1000);
  assert.equal(large.sidebarWidth, 480);
  assert.equal(large.chatWidth, 1600);
  assert.equal(large.navHeight, 600);
  assert.equal(p.sidebarWidth,480);
});
test("mobile drawer and hidden desktop sidebar leave the full width to the workspace", () => {
  assert.equal(effectiveLayout(DEFAULT_LAYOUT, 390, 700).mainWidth, 390);
  assert.equal(effectiveLayout({...DEFAULT_LAYOUT,sidebarHidden:true}, 1280, 900).mainWidth,1280);
});
