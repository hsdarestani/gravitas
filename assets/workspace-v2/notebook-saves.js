// Keep unsaved drafts through Workspace reads and serialize revision updates per notebook.
export function notebookSaves(write, changed, delay=350) {
  const drafts=new Map();

  function schedule(key,draft,wait) {
    clearTimeout(draft.timer);
    draft.timer=setTimeout(()=>{
      draft.timer=null;
      if (!draft.saving) void commit(key,draft);
    },wait);
    changed(key,draft);
  }

  async function commit(key,draft) {
    draft.saving=true;
    const generation=draft.generation;
    try {
      const blocks=draft.report.blocks.map(({id,type,text,task,items,filename,caption,event})=>(
        {id,type,text,task,items,filename,caption,event}
      ));
      const result=await write({...draft.descriptor,revision:draft.report.revision||0,blocks});
      draft.report.revision=result.revision;
      draft.report.updatedAt=new Date().toISOString();
      if (draft.generation===generation) drafts.delete(key);
    } catch (error) {
      draft.error=error;
      clearTimeout(draft.timer);
      draft.timer=null;
    } finally {
      draft.saving=false;
      if (drafts.has(key)&&!draft.error&&!draft.timer) schedule(key,draft,0);
      else changed(key,drafts.get(key));
    }
  }

  return {
    drafts,
    queue(key,report,descriptor) {
      const draft=drafts.get(key)||{generation:0,timer:null,saving:false,error:null};
      Object.assign(draft,{report,descriptor,generation:draft.generation+1,error:null});
      drafts.set(key,draft);
      schedule(key,draft,delay);
    },
    retry(key) {
      const draft=drafts.get(key);
      if (draft?.error&&!draft.saving) {
        draft.error=null;
        schedule(key,draft,0);
      }
    },
  };
}
