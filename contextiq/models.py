from typing import Literal, Annotated
from pydantic import BaseModel, Field, ConfigDict, model_validator
from .security import safe_text
ID=r"^[A-Za-z][A-Za-z0-9_.-]{0,79}$"
KEY=r"^[A-Za-z][A-Za-z0-9_.-]{0,79}:[A-Za-z][A-Za-z0-9_.-]{0,79}$"
class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)
class FieldMeta(Strict):
    name:str=Field(pattern=ID)
    type:str=Field(min_length=1,max_length=80)
    required:bool=False
    references:list[Annotated[str,Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,79}(:[A-Za-z][A-Za-z0-9_.-]{0,79})?$")]]=Field(default_factory=list,max_length=10)
class Asset(Strict):
    key:str=Field(pattern=ID)
    name:str=Field(min_length=1,max_length=120)
    kind:Literal["application","service","object","table","workflow","rule","configuration","data_store"]
    owner:str=Field(default="Unassigned",max_length=100)
    description:str=Field(default="",max_length=1000)
    criticality:Literal["low","medium","high","critical"]="medium"
    fields:list[FieldMeta]=Field(default_factory=list,max_length=200)
    rules:list[str]=Field(default_factory=list,max_length=30)
    @model_validator(mode="after")
    def unique(self):
        if len({x.name for x in self.fields})!=len(self.fields):raise ValueError("Duplicate field")
        if any(len(x)>500 for x in self.rules):raise ValueError("Rule too long")
        return self
class Edge(Strict):
    consumer:str=Field(pattern=KEY)
    dependency:str=Field(pattern=KEY)
    relation:Literal["depends_on","reads","writes","invokes","references","enforces"]
    evidence:str=Field(min_length=1,max_length=500)
class Snapshot(Strict):
    source:str=Field(pattern=ID)
    classification:Literal["synthetic","public","internal"]="internal"
    assets:list[Asset]=Field(max_length=250)
    edges:list[Edge]=Field(default_factory=list,max_length=1000)
    @model_validator(mode="after")
    def validate_graph(self):
        if len({a.key for a in self.assets})!=len(self.assets):raise ValueError("Duplicate asset")
        valid={self.source+":"+a.key for a in self.assets}
        if any(e.consumer not in valid for e in self.edges):raise ValueError("Edge consumer must belong to source and exist")
        if len({(e.consumer,e.dependency,e.relation) for e in self.edges})!=len(self.edges):raise ValueError("Duplicate relationship")
        return self
class Run(Strict):
    kind:Literal["discover","impact","document","sync_salesforce","sync_servicenow","mcp_lookup"]
    query:str=Field(default="",max_length=500)
    target:str=Field(default="",max_length=170)
    use_model:bool=False
    external_query_classification:Literal["public","synthetic","internal"]="internal"
    max_calls:int=Field(default=4,ge=0,le=15)
    max_tokens:int=Field(default=3000,ge=0,le=100000)
    max_cost_micro:int=Field(default=100000,ge=0,le=10000000)
    deadline_seconds:int=Field(default=300,ge=15,le=86400)
    @model_validator(mode="after")
    def required_inputs(self):
        import re
        if self.kind=="impact" and not re.fullmatch(KEY,self.target):raise ValueError("Impact target must be an asset ID")
        if self.kind=="mcp_lookup" and (not self.query or self.external_query_classification=="internal"):raise ValueError("Lookup requires explicitly public/synthetic query")
        if self.kind!="impact" and self.target:raise ValueError("Target only applies to impact")
        if self.use_model and self.kind!="document":raise ValueError("Model permitted only for documentation")
        return self
class Review(Strict):
    approve:bool
    note:str=Field(min_length=1,max_length=400)
class Schedule(Strict):
    connector:Literal["salesforce","servicenow"]
    interval_seconds:int=Field(ge=300,le=2592000)
class Feedback(Strict):
    rating:int=Field(ge=1,le=5)
    note:str=Field(default="",max_length=500)
