from pydantic import BaseModel, Field

class ChatOut(BaseModel):
    in_scope: bool = Field(description="False when the question is not about this subject, its syllabus or this paper")
    answer: str = Field(description="The answer in simple language (markdown). Empty if out of scope.")

class Question(BaseModel):
    qno: str = Field(description="Question number as printed, e.g. 'Q2(a)'")
    text: str = Field(description="The question, shortened to at most 140 characters")
    marks: float = Field(description="Marks for this question; 0 if not printed")
    unit: str = Field(description="Syllabus unit this question belongs to: I, II, III, IV or ?")
    topic: str = Field(description="Closest syllabus topic, at most 6 words")
    exam: str = Field(description="Exam this question is from, e.g. 'End Term Jan 2024'")

class Extraction(BaseModel):
    questions: list[Question]

class MCQ(BaseModel):
    question: str
    options: list[str]
    answer_index: int
    explanation: str
    unit: str

class QuizOut(BaseModel):
    questions: list[MCQ]

class Card(BaseModel):
    front: str
    back: str
    unit: str

class CardsOut(BaseModel):
    cards: list[Card]

class Prediction(BaseModel):
    question: str
    topic: str
    unit: str
    marks: int
    why: str

class PredictOut(BaseModel):
    predictions: list[Prediction]

class CheckOut(BaseModel):
    score: float = Field(description="Score out of 10")
    strengths: list[str]
    missing: list[str]
    model_answer: str
