# 1. Choose the base image
FROM python:3.12-slim

# 2. Configure Python
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# 3. Set the working directory inside the container
WORKDIR /app

# 4. Copy dependency definitions
COPY requirements.txt .

# 5. Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# 6. Copy backend application code
COPY . .

# 7. Document the port used by the application
EXPOSE 8000

# 8. Start the FastAPI application
CMD [ "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000" ]