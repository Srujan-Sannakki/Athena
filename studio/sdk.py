"""Small Python client. Keep the client alive to retain a private browser-equivalent session."""
from base64 import b64encode
from pathlib import Path
import time
from urllib.parse import urlsplit
import httpx


class Athena:
    def __init__(self, url="http://127.0.0.1:8010", token=None, *, email=None, password=None):
        self.client = httpx.Client(base_url=url.rstrip("/")+"/studio-api/",
                                   trust_env=urlsplit(url).hostname not in ("127.0.0.1","localhost","::1"),
                                   headers={"X-Athena-Request":"1"},timeout=90)

        if token:
            self.post("join",token=token)
        elif email and password:
            self.post("auth/login",email=email,password=password)
        else:
            self.client.close()
            raise ValueError("Provide email and password or a team token.")

    def post(self,action,**data):
        response = self.client.post(action,json=data)
        response.raise_for_status()
        return response.json()

    def extract(self,path,sheet=None):
        """Upload a PDF, XLSX, DOCX or text file and return its extracted text."""
        file = Path(path)
        return self.post("extract",name=file.name,content=b64encode(file.read_bytes()).decode(),sheet=sheet)

    def remember(self,title,text,private=False):
        """Save a workspace note. Private notes are used only when every model is local."""
        return self.post("memory_save",title=title,text=text,private=private)

    def recall(self,query):
        return self.post("memory_search",query=query)

    def forget(self,memory):
        return self.post("memory_forget",id=memory)

    def performance(self):
        return self.client.get("home").raise_for_status().json()["performance"]

    def create(self,goal,**options):
        return self.post("create",goal=goal,**options)

    def plan(self,goal,**options):
        return self.post("plan",goal=goal,**options)

    def answer(self,proposal,answer,**settings):
        return self.post("plan_answer",session=proposal["session"],answer=answer,settings=settings)

    def recover(self,run,**limits):
        return self.post("recover_plan",id=run["id"],version=run["version"],**limits)

    def commit(self,proposal,plan=None):
        return self.post("plan_commit",session=proposal["session"],plan=plan)

    def status(self,job):
        return self.client.get("jobs/"+job).raise_for_status().json()

    def control(self,run,action,**options):
        return self.post(action,id=run["id"],version=run["version"],**options)

    def wait(self,job,timeout=300):
        deadline = time.monotonic()+timeout
        while time.monotonic()<deadline:
            result = self.status(job)
            if result["state"] not in ("ready","running"):
                return result
            time.sleep(.5)
        raise TimeoutError("Run still active")

    def download(self,job):
        return self.client.get("jobs/"+job+"/download").raise_for_status().content

    def close(self):
        try:
            self.post("auth/logout")
        finally:
            self.client.close()


def read_tool(name, url, description, input_field="q", mcp_method=None, credential=None, params=None, post=False):
    """Create a registration for the owner's ATHENA_READ_TOOLS JSON mapping."""
    spec = dict(url=url,readonly=True,description=description,method=mcp_method,
                kind="mcp" if mcp_method else "post" if post else "get",credential=credential)
    spec.update({"params":params} if params else {"input":input_field})
    return {"ext_"+name:spec}
