from pydantic import BaseModel, field_validator
from typing import Literal, Optional


class UserRegister(BaseModel):
    username: str
    password: str

    @field_validator("username")
    @classmethod
    def username_length(cls, v: str) -> str:
        if len(v.strip()) < 3:
            raise ValueError("Lietotājvārdam jābūt vismaz 3 rakstzīmēm")
        return v.strip()

    @field_validator("password")
    @classmethod
    def password_length(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Parolei jābūt vismaz 8 rakstzīmēm")
        return v


class UserLogin(BaseModel):
    username: str
    password: str


class Token(BaseModel):
    access_token: str
    token_type: str


class LLMConfigIn(BaseModel):
    api_key: Optional[str] = None
    base_url: str
    model: str


class LLMConfigOut(BaseModel):
    base_url: str
    model: str
    has_api_key: bool


class ProjectCreate(BaseModel):
    name: str


class ProjectOut(BaseModel):
    id: int
    name: str
    project_context_name: Optional[str]
    risk_register_name: Optional[str]
    created_at: str


class AnalysisRequest(BaseModel):
    project_id: int
    story: str


class AnalysisSaveRequest(BaseModel):
    project_id: int
    story: str
    result_json: str



class RiskCriterion(BaseModel):
    value: str
    comment: str


class NewRisk(BaseModel):
    id: str
    description: str
    cause: str
    probability: RiskCriterion
    impact: RiskCriterion
    priority: RiskCriterion
    mitigation: str


class UpdatedRisk(BaseModel):
    id: str
    status: Literal["increased", "unchanged", "decreased", "resolved"]
    reason: str


class AnalysisSummary(BaseModel):
    overall_risk_level: Literal["High", "Medium", "Low"]
    key_concerns: list[str]
    recommendations: list[str]


class AnalysisResult(BaseModel):
    new_risks: list[NewRisk]
    updated_risks: list[UpdatedRisk]
    summary: AnalysisSummary


class AnalysisOut(BaseModel):
    id: int
    project_id: int
    story: str
    result_json: str
    created_at: str
