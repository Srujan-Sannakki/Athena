"""Dependency-free regression checks for the Studio's contextual help and paint wipe."""
import re
import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class WorkspaceDesignTests(unittest.TestCase):
    def test_shared_workspace_design_tokens_and_cascade(self):
        html = (ROOT / "web/studio/index.html").read_text()
        css = (ROOT / "web/studio/workspace-design.css").read_text()
        self.assertRegex(html, r'href="integrations.css"><link rel="stylesheet" href="workspace-design.css[^"]*"')
        sizes = dict(re.findall(r"--type-([a-z]+):(\d+)px", css))
        self.assertEqual(sizes, {"caption": "12", "body": "16", "section": "24", "display": "32"})
        for value in re.findall(r"--s\d+:(\d+)px", css):
            self.assertEqual(int(value) % 8, 0)
        self.assertTrue(all(value.startswith("var(--type-") for value in
                            re.findall(r"font-size:([^;!}]+)", css)))
        self.assertIn(":root[data-theme=light] #workspace", css)
        self.assertIn("prefers-reduced-transparency:reduce", css)
        self.assertIn("font-variant-numeric:tabular-nums", css)
        self.assertNotIn("@import", css)


@unittest.skipUnless(shutil.which("node"), "Node.js required for frontend checks")
class WorkspaceUiTests(unittest.TestCase):
    def run_js(self, source):
        result = subprocess.run(
            ["node", "-"], input=source, text=True, cwd=ROOT,
            capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_support_search_and_links(self):
        self.run_js(r"""
const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const html=fs.readFileSync("web/studio/index.html","utf8");
const context=vm.createContext({});
vm.runInContext(fs.readFileSync("web/studio/support.js","utf8"),context);
const match=context.supportMatches;
assert.ok(match("Configure sandbox execution", "developer", "SANDBOX configure", "all"));
assert.ok(!match("Configure sandbox execution", "developer", "sandbox", "account"));
assert.ok(!match("Configure sandbox execution", "developer", "password", "all"));
assert.ok(match("Password recovery", "account", "   ", "account"));
assert.match(html, /id="athenaSupportDialog" aria-labelledby="athenaSupportTitle"/);
assert.match(html, /id="athenaSupportSearch"[^>]*aria-label="Search help topics"/);
assert.match(html, /id="workspaceSupport"[^>]*data-athena-support/);
assert.match(html, /id="athenaSupportLauncher"[^>]*aria-controls="athenaSupportDialog"/);
assert.ok(html.includes("Athena/issues"));
assert.ok(html.includes("Athena/blob/main/SECURITY.md"));
""")

    def test_guide_contexts_and_target_ids(self):
        self.run_js(r"""
const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const html=fs.readFileSync("web/studio/index.html","utf8");
const ids=new Set([...html.matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]));
const context=vm.createContext({});
vm.runInContext(fs.readFileSync("web/studio/guide.js","utf8"),context);
const guides=vm.runInContext("studioGuides",context);
const views=["commandCenter","create","editor","detail","queue","agentDirectory","profilePage","integrationsPage"];
const tabs=["tabDiscover","tabSaved","tabMemory","tabUsage"];
for(const view of views) assert.equal(context.studioGuideContext(view),guides[view]);
for(const tab of tabs) assert.equal(context.studioGuideContext("saved",tab),guides[tab]);
assert.equal(context.studioGuideContext("saved",null),guides.tabDiscover);
for(const [view,guide] of Object.entries(guides)){
  assert.ok(ids.has(view),view);
  assert.ok(guide.title && guide.intro && guide.topics.length>=2,view);
  for(const [label,copy,target,action] of guide.topics){
    assert.ok(label&&copy,view);
    if(target){
      assert.ok(ids.has(target),target);
      assert.ok(action,target);
      assert.ok(!["profileDelete","stop","logout"].includes(target),target);
    }
  }
}
assert.match(html,/id="help"[^>]*aria-controls="studioGuide"/);
assert.match(html,/<dialog id="studioGuide" aria-labelledby="studioGuideTitle">/);
""")

    def test_guide_target_ignores_hidden_disabled_and_empty_sections(self):
        self.run_js(r"""
const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
function element({hidden=false,disabled=false,section=false,empty=false}={}){
 return {closest:()=>hidden?{}:null,disabled,matches:()=>section,children:empty?[]:[{}],textContent:empty?"":"Content"};
}
const elements={visible:element(),hidden:element({hidden:true}),disabled:element({disabled:true}),
 empty:element({section:true,empty:true}),section:element({section:true})};
const context=vm.createContext({$:id=>elements[id]});
vm.runInContext(fs.readFileSync("web/studio/guide.js","utf8"),context);
assert.equal(context.studioGuideTarget("visible"),elements.visible);
assert.equal(context.studioGuideTarget("section"),elements.section);
for(const id of ["hidden","disabled","empty","missing",null])assert.equal(context.studioGuideTarget(id),null);
""")

    def test_ink_front_covers_viewport(self):
        self.run_js(r"""
const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const context=vm.createContext({matchMedia:()=>({matches:false})});
vm.runInContext(fs.readFileSync("web/studio/workspace-ui.js","utf8"),context);
const parse=s=>s.match(/-?\d+\.\d+px -?\d+\.\d+px/g).map(pair=>pair.split(" ").map(parseFloat));
function inside(points,x,y){
 let result=false;
 for(let i=0,j=points.length-1;i<points.length;j=i++){
  const [a,b]=points[i],[c,d]=points[j];
  if((b>y)!==(d>y)&&x<(c-a)*(y-b)/(d-b)+a)result=!result;
 }
 return result;
}
for(const [w,h] of [[390,844],[768,1024],[1024,768],[1440,900],[2560,1440]]){
 const x=w-72,y=28;
 const {start,end}=context.inkFront(x,y,w,h),a=parse(start),b=parse(end);
 assert.equal(a.length,96);assert.equal(b.length,96);
 assert.ok(a.every(p=>p[0]===x&&p[1]===y));
 for(let i=0;i<=20;i++)for(let j=0;j<=20;j++)
  assert.ok(inside(b,w*i/20,h*j/20),"Viewport must be completely covered");
}
""")
