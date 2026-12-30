import json
import logging
import re
from typing import Any

import requests
from django.conf import settings
from pydantic import BaseModel
from sklearn.metrics.pairwise import cosine_similarity

from ..schemas import ScoreExplanation
from .clients import OLLAMA_URL, get_dense_model
from .rag_vector import retrieve_chunks


def analyze_subject_with_ollama[T: BaseModel](subject_text: str, subject_type: str, subject_schema: type[T]) -> Any:
    prompt = f"""
    You are an HR assistant. Extract the requested information from this {subject_type}.

    {subject_type.capitalize()}:
    {subject_text}
    """
    response = requests.post(
        f"{settings.LLM_BASE_URL.rstrip('/')}/chat/completions",
        headers={
            "Authorization": f"Bearer {settings.LLM_API_KEY}",
            "Content-Type": "application/json",
        },
        json={
            "model": settings.LLM_MODEL,
            "messages": [
                {"role": "user", "content": prompt}
            ],
            "stream": False,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "subject_schema",
                    "strict": True,
                    "schema": subject_schema.model_json_schema(),
                },
            },
        },
        timeout=900,
    )

    logging.info("LLM status: %s", response.status_code)
    logging.info("LLM response: %s", response.text[:3000])
    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"]
    return subject_schema.model_validate_json(content)


def parse_ollama_json_response(response_text: Any) -> Any:
    try:
        result_text = ""
        if hasattr(response_text, "iter_lines"):
            for line in response_text.iter_lines():
                if line:
                    try:
                        data = json.loads(line)
                        if "response" in data:
                            result_text += data["response"]
                    except json.JSONDecodeError:
                        pass
        else:
            # If not streaming, assume .text or raw string
            result_text = getattr(response_text, "text", str(response_text))

        # Remove mark down formatting if exists
        clean_text = result_text.strip()
        clean_text = re.sub(r"^```json", "", clean_text)
        clean_text = re.sub(r"```$", "", clean_text)

        # Trim leading/trailing whitespace or junk
        json_start = clean_text.find("{")
        json_end = clean_text.rfind("}") + 1

        if json_start != -1 and json_end != -1:
            json_str = clean_text[json_start:json_end]
            try:
                return json.loads(json_str)  # ✅ Return as dict
            except json.JSONDecodeError:
                pass  # Fall back to raw text

            # Step 3: Return plain text if not JSON
        return result_text

    except Exception as e:
        return {"error": f"Failed to parse JSON: {str(e)}"}


def calculate_resume_job_score_description(resume_text: str, job_description: str, score: float):
    prompt = f"""
        The calculated compatibility score is {score}.

        Based on the resume and job description,
        provide a brief explanation for this score.

        Return ONLY the following JSON:
        {{
          "reason": "<brief explanation why this score was given>"
        }}

        Resume:
        \"\"\"
        {resume_text}
        \"\"\"

        Job Description:
        \"\"\"
        {job_description}
        \"\"\"

        Score: {score}
    """

    response = requests.post(
        OLLAMA_URL,
        json={
            "model": settings.OLLAMA_MODEL,
            "prompt": prompt,
            "stream": False,
            "format": ScoreExplanation.model_json_schema(),
        },
        timeout=600,
    )

    if response.status_code == 200:
        raw_json = response.json()["response"]
        return ScoreExplanation.model_validate_json(raw_json)
    else:
        return ScoreExplanation(reason="Error: Could not process this request")


def generate_cover_letter(resume_text: str, job_description: str) -> str | dict:
    prompt = f"""
       You are a professional career assistant. Write a concise and tailored cover letter
       for the following job, using the candidate's resume details.

       Candidate Resume:
       {resume_text}

       Job Description:
       {job_description}

       Instructions:
       - Keep it professional and engaging
       - Highlight matching skills and experience
       - Keep it under 250 words
       - Output only the cover letter text
       """

    response = requests.post(
        OLLAMA_URL, json={"model": settings.OLLAMA_MODEL, "prompt": prompt, "stream": False}, timeout=900
    )

    if response.status_code == 200:
        return parse_ollama_json_response(response)
    else:
        return "Error: Could not this process"


def calculate_similarity_score(resume_value: str, job_value: str) -> float:
    embeddings = get_dense_model().encode([resume_value, job_value])
    similarity = cosine_similarity([embeddings[0]], [embeddings[1]])
    return float(similarity[0][0])


def answer_question(
    question: str,
    resume_id: int,
    job_id: int,
    top_k: int,
    resume_filters: dict[str, str],
    job_filters: dict[str, str],
) -> str:

    context_chunks = retrieve_chunks(question, resume_id, job_id, resume_filters, job_filters, top_k)
    context = "\n\n".join(context_chunks)

    prompt = f"""
    Answer the question using ONLY the context below. If the answer isn't in the context, say so.

    Context:
    {context}

    Question: {question}
    """
    response = requests.post(
        f"{settings.LLM_BASE_URL.rstrip('/')}/chat/completions",
        headers={
            "Authorization": f"Bearer {settings.LLM_API_KEY}",
            "Content-Type": "application/json",
        },
        json={
            "model": settings.LLM_MODEL,
            "messages": [
                {"role": "user", "content": prompt}
            ],
            "stream": False,
        },
        timeout=900,
    )

    response.raise_for_status()

    return response.json()["response"]



if __name__ == "__main__":
    print("the ollama.py module is imported...")
