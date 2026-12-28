import logging

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from django.shortcuts import get_object_or_404

from ..models import JobModel, ResumeModel
from ..serializers import AskAboutMatchRequestSerializer, AskAboutMatchResponseSerializer
from ..vector.ollama import answer_question
from ..vector.rag_vector import ingest_job, ingest_resume, is_ingested


class AskAboutMatchView(APIView):
    @extend_schema(
        tags=["ASKAboutMatch"],
        parameters=[
            OpenApiParameter(name="job_id", type=int, location=OpenApiParameter.PATH),
            OpenApiParameter(name="resume_id", type=int, location=OpenApiParameter.PATH),
        ],
        request=AskAboutMatchRequestSerializer,
        responses={200: AskAboutMatchResponseSerializer},
    )
    def post(self, request, resume_id, job_id):
        try:
            serializer = AskAboutMatchRequestSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            data = serializer.validated_data

            resume = get_object_or_404(ResumeModel, id=resume_id)
            job = get_object_or_404(JobModel, id=job_id)

            if not is_ingested(resume_id, job_id):
                ingest_job(job=job)
                ingest_resume(resume=resume)

            answer = answer_question(
                question=data["question"],
                resume_id=resume_id,
                job_id=job_id,
                resume_filters=data["resume_filters"],
                job_filters=data["job_filters"],
                top_k=data["top_k"],
            )
            return Response(data={"status": "success", "result": {"answer": answer}}, status=status.HTTP_200_OK)
        except Exception:
            logging.exception("AskAboutMatchView failed")
            return Response(
                {"status": "error", "error_message": "Could not answer the question"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )