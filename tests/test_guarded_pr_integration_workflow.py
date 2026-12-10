from pathlib import Path
import subprocess
import textwrap
import unittest

ROOT=Path(__file__).resolve().parents[1]
WORKFLOW=(ROOT/'.github/workflows/vestra-guarded-pr-integration.yml').read_text()

class GuardedIntegrationTests(unittest.TestCase):
    def test_explicit_opt_in_and_same_sha_four_gates(self):
        for term in ("vestra-auto-merge", "head_sha:head", "webkit-iphone (1)", "webkit-iphone (2)", "architecture-invariants.yml", "runtime-js-syntax.yml", "browser-e2e.yml"):
            self.assertIn(term,WORKFLOW)
    def test_merge_protection(self):
        for term in ("fresh.head.sha!==head","fresh.base.sha!==currentMain",
                     "latestCompare.behind_by!==0","fresh.mergeable!==true",
                     "sha:head","merge_method:'squash'","break;"):
            self.assertIn(term,WORKFLOW)
    def test_workflow_run_uses_trusted_main_without_untrusted_checkout(self):
        self.assertIn("workflow_run:",WORKFLOW)
        self.assertNotIn("actions/checkout",WORKFLOW)
        self.assertIn("requestedLabel",WORKFLOW)
        self.assertIn("secrets.VESTRA_INTEGRATION_TOKEN",WORKFLOW)
        self.assertNotIn("secrets.GITHUB_TOKEN",WORKFLOW)

    def test_executed_workflow_retries_read_lazily_and_never_retries_merge(self):
        script=textwrap.dedent(WORKFLOW.split("          script: |\n",1)[1])
        runner=r"""
const assert=require('node:assert/strict');
const fs=require('node:fs');
const AsyncFunction=Object.getPrototypeOf(async function(){}).constructor;
const workflow=new AsyncFunction('github','core','context','setTimeout',fs.readFileSync(0,'utf8'));
async function scenario(mode){
  const read=[], write=[], delay=[], gates=[];
  const base={ref:'main',sha:'main'}, head={sha:'candidate'};
  const eligible={base,head,number:8,labels:[{name:'vestra-auto-merge'}]};
  const unchecked={...eligible,number:6,labels:[]};
  const err=(status)=>Object.assign(new Error('GitHub API'),{status});
  const github={
    rest:{
      pulls:{
        list:async({page,per_page})=>{
          assert.equal(per_page,30);
          read.push(page);
          if(mode==='retry-exhausted')throw err(504);
          if(mode==='permanent')throw err(403);
          if(mode==='recover'&&read.length===1)throw err(504);
          if(page===1)return {data:mode==='recover'?[eligible,unchecked]:[unchecked],
                             headers:{link:'<https://api.github.test/page/2>; rel="next"'}};
          if(page===2&&mode==='later')return {data:[eligible],headers:{link:'<next>; rel="next"'}};
          assert.fail('unexpected page '+page);
        },
        get:async()=>({data:{...eligible,state:'open',mergeable:true}}),
        merge:async({pull_number,sha})=>{
          write.push([pull_number,sha]);
          if(mode==='later')throw err(504);
          return {data:{merged:true}};
        }
      },
      git:{getRef:async()=>({data:{object:{sha:'main'}}})},
      repos:{compareCommits:async()=>({data:{behind_by:0,status:'ahead'}})},
      actions:{
        listWorkflowRuns:async({head_sha,workflow_id})=>{
          assert.equal(head_sha,'candidate');
          gates.push(workflow_id);
          return {data:{workflow_runs:[{head_sha,status:'completed',conclusion:'success',id:10}]}};
        }
      }
    },
    paginate:async()=>['webkit-iphone (1)','webkit-iphone (2)'].map(name=>({name,status:'completed',conclusion:'success'}))
  };
  const exec=()=>workflow(github,{notice(){},warning(){}},{repo:{owner:'possn',repo:'Vestra'}},
                          (cb,ms)=>{delay.push(ms);cb();});
  if(mode==='permanent'||mode==='retry-exhausted')await assert.rejects(exec);
  else await exec();
  return {read,write,delay,gates};
}
(async()=>{
  const desired=['runtime-js-syntax.yml','unit-suite.yml','architecture-invariants.yml','browser-e2e.yml'];
  assert.deepEqual(await scenario('recover'),{read:[1,1],write:[[8,'candidate']],delay:[250],gates:desired});
  assert.deepEqual(await scenario('later'),{read:[1,2],write:[[8,'candidate']],delay:[],gates:desired});
  assert.deepEqual(await scenario('permanent'),{read:[1],write:[],delay:[],gates:[]});
  assert.deepEqual(await scenario('retry-exhausted'),{read:[1,1,1],write:[],delay:[250,500],gates:[]});
})().catch(error=>{console.error(error);process.exitCode=1;});
"""
        run=subprocess.run(["node","-e",runner],input=script,text=True,capture_output=True,check=False)
        self.assertEqual(run.returncode,0,run.stderr)


if __name__=="__main__": unittest.main()
