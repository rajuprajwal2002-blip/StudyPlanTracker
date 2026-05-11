from flask import Flask, render_template, request, redirect, session, send_file, jsonify, url_for
from pymongo import MongoClient
from bson.objectid import ObjectId
from datetime import datetime
import gridfs
import io
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
import random

app = Flask(__name__)
app.secret_key = "super_secret_key"

# ================= MONGODB =================
client = MongoClient("mongodb://localhost:27017")
db = client["StudyPlannerTrackerDB"]

users = db["users"]
pending_users = db["pending_users"]
subjects_collection = db["subjects"]
questions_collection = db["questions"]
quiz_scores_collection = db["quiz_scores"]
fs = gridfs.GridFS(db)

# ================= DEFAULT USERS =================
def create_default_users():
    default_users = [
        {"username": "student1", "password": "1234", "role": "student"},
        {"username": "student2", "password": "1234", "role": "student"},
        {"username": "admin", "password": "admin123", "role": "admin"},
    ]

    for user in default_users:
        if not users.find_one({"username": user["username"]}):
            users.insert_one({
                "username": user["username"],
                "password": user["password"],
                "role": user["role"],
                "total_seconds": 0,
                "subject_seconds": {},
                "created_at": datetime.now()
            })

create_default_users()

# ================= LOGIN =================
@app.route("/")
def login_page():
    return render_template("login.html")

@app.route("/login", methods=["POST"])
def login():
    username = request.form["username"]
    password = request.form["password"]

    user = users.find_one({"username": username, "password": password})
    if not user:
        return render_template("login.html", error="Invalid credentials")

    session["username"] = username
    session["role"] = user["role"]

    return redirect("/admin" if user["role"] == "admin" else "/student")

# ================= REGISTER =================
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("register.html")

    name = request.form["name"]
    course = request.form["course"]
    email = request.form["email"]
    username = request.form["username"]

    if users.find_one({"username": username}) or pending_users.find_one({"username": username}):
        return render_template("register.html", error="Username already exists")

    pending_users.insert_one({
        "name": name,
        "course": course,
        "email": email,
        "username": username,
        "requested_at": datetime.now()
    })

    return render_template("register.html", success="Request sent to Admin")

# ================= ADMIN DASHBOARD =================
@app.route("/admin")
def admin_dashboard():
    if session.get("role") != "admin":
        return "Access Denied", 403

    students = list(users.find({"role": "student"}))
    for s in students:
        s["_id"] = str(s["_id"])
        s["total_minutes"] = s.get("total_seconds", 0) // 60

    subjects = list(subjects_collection.find())
    for sub in subjects:
        sub["_id"] = str(sub["_id"])

    pending = list(pending_users.find())
    for p in pending:
        p["_id"] = str(p["_id"])

    notes = list(db.fs.files.find())
    for n in notes:
        n["_id"] = str(n["_id"])

    return render_template(
        "admin_dashboard.html",
        students=students,
        subjects=subjects,
        pending_requests=pending,
        notes=notes
    )
@app.route("/view_profile/<student_id>")
def view_profile(student_id):
    if session.get("role") != "admin":
        return "Access Denied", 403

    student = users.find_one({"_id": ObjectId(student_id)})
    if not student:
        return "Student Not Found", 404

    total_minutes = student.get("total_seconds", 0) // 60
    subject_seconds = student.get("subject_seconds", {})

    subject_data = []
    for sub_id, seconds in subject_seconds.items():
        subject = subjects_collection.find_one({"_id": ObjectId(sub_id)})
        if subject:
            subject_data.append({
                "name": subject["name"],
                "minutes": seconds // 60
            })

    return render_template(
        "student_profile.html",
        student=student,
        total_minutes=total_minutes,
        subject_data=subject_data
    )
@app.route("/student_analytics/<student_id>")
def student_analytics(student_id):
    if session.get("role") != "admin":
        return "Access Denied", 403

    try:
        student = users.find_one({"_id": ObjectId(student_id)})
    except:
        return "Invalid Student ID", 400

    if not student:
        return "Student Not Found", 404

    student["_id"] = str(student["_id"])

    total_seconds = student.get("total_seconds", 0)
    total_minutes = total_seconds // 60

    subject_seconds = student.get("subject_seconds", {})

    subjects = []

    for sub_id, seconds in subject_seconds.items():
        subject = subjects_collection.find_one({"_id": ObjectId(sub_id)})

        if subject:
            minutes = seconds // 60

            # Target = 120 mins per subject
            progress = (minutes / 120) * 100 if minutes > 0 else 0
            progress = min(progress, 100)

            subjects.append({
                "name": subject["name"],
                "time": minutes,
                "progress": round(progress, 0)
            })

    return render_template(
        "student_analytics.html",
        student=student,
        subjects=subjects,
        total_minutes=total_minutes
    )


# ================= APPROVE / REJECT =================
@app.route("/approve_user/<request_id>")
def approve_user(request_id):
    if session.get("role") != "admin":
        return "Access Denied", 403

    request_user = pending_users.find_one({"_id": ObjectId(request_id)})

    if request_user:
        users.insert_one({
            "username": request_user["username"],
            "password": "1234",
            "role": "student",
            "total_seconds": 0,
            "subject_seconds": {},
            "created_at": datetime.now()
        })
        pending_users.delete_one({"_id": ObjectId(request_id)})

    return redirect("/admin")

@app.route("/reject_user/<request_id>")
def reject_user(request_id):
    if session.get("role") != "admin":
        return "Access Denied", 403

    pending_users.delete_one({"_id": ObjectId(request_id)})
    return redirect("/admin")

# ================= ADD / DELETE SUBJECT =================
@app.route("/add_subject", methods=["POST"])
def add_subject():
    if session.get("role") != "admin":
        return "Access Denied", 403

    subject_name = request.form.get("subject_name")

    if not subject_name:
        return redirect("/admin")

    if not subjects_collection.find_one({"name": subject_name}):
        subjects_collection.insert_one({
            "name": subject_name,
            "created_at": datetime.now()
        })

    return redirect("/admin")


@app.route("/delete_subject/<subject_id>")
def delete_subject(subject_id):
    if session.get("role") != "admin":
        return "Access Denied", 403

    subjects_collection.delete_one({"_id": ObjectId(subject_id)})
    return redirect("/admin")

# ================= UPLOAD NOTE =================
@app.route("/upload_note", methods=["POST"])
def upload_note():
    if session.get("role") != "admin":
        return "Access Denied", 403

    subject_id = request.form["subject_id"]
    file = request.files["note_file"]

    if file:
        fs.put(
            file,
            filename=file.filename,
            subject_id=subject_id,
            uploaded_at=datetime.now()
        )

    return redirect("/admin")

# ================= STUDENT DASHBOARD =================
@app.route("/student")
def student_dashboard():

    if session.get("role") != "student":
        return redirect("/")

    user = users.find_one({"username": session["username"]})

    # ================= SUBJECTS =================
    subjects = list(subjects_collection.find())

    for s in subjects:
        subject_id = str(s["_id"])
        s["_id"] = subject_id

        # 🔹 Fetch Notes
        notes_data = list(db.fs.files.find({"subject_id": subject_id}))
        s["notes"] = [
            {
                "_id": str(note["_id"]),
                "filename": note["filename"]
            }
            for note in notes_data
        ]

        # 🔹 Fetch Questions (Minimum 5 Required)
        questions = list(
            questions_collection.find({"subject_id": subject_id})
        )

        if len(questions) >= 5:
            random.shuffle(questions)
            selected = questions[:5]

            for q in selected:
                q["_id"] = str(q["_id"])

            s["quiz_questions"] = selected
        else:
            s["quiz_questions"] = []

    total_subjects = len(subjects)

    # ================= QUIZ SCORES =================
    quiz_scores = list(
        quiz_scores_collection.find({"username": session["username"]})
        .sort("taken_at", 1)
    )

    total_quizzes = len(quiz_scores)

    # ================= SCORE CALCULATION =================
    percentages = []

    for q in quiz_scores:
        q["_id"] = str(q["_id"])
        if isinstance(q.get("percentage"), (int, float)):
            percentages.append(q["percentage"])

    if percentages:
        average_score = round(sum(percentages) / len(percentages), 2)
        highest_score = max(percentages)
    else:
        average_score = 0
        highest_score = 0

    # ================= STUDY TIME =================
    total_minutes = user.get("total_seconds", 0) // 60

    # ================= PERFORMANCE LEVEL =================
    if average_score >= 85:
        student_level = "Excellent"
    elif average_score >= 70:
        student_level = "Very Good"
    elif average_score >= 50:
        student_level = "Good"
    elif average_score > 0:
        student_level = "Average"
    else:
        student_level = "Beginner"

    # ================= SAFE CHART DATA =================
    chart_labels = []
    chart_values = []

    for q in quiz_scores:
        taken_at = q.get("taken_at")

        if isinstance(taken_at, datetime):
            chart_labels.append(taken_at.strftime("%d-%b"))
        elif taken_at:
            chart_labels.append(str(taken_at))
        else:
            chart_labels.append("Unknown")

        chart_values.append(q.get("percentage", 0))

    # ================= RENDER =================
    return render_template(
        "student_dashboard.html",
        username=session["username"],
        subjects=subjects,
        total_subjects=total_subjects,
        total_quizzes=total_quizzes,
        average_score=average_score,
        highest_score=highest_score,
        total_minutes=total_minutes,
        student_level=student_level,
        chart_labels=chart_labels,
        chart_values=chart_values
    )



# ================= SUBJECT PAGE (OLD KEPT) =================
@app.route("/subject/<subject_id>")
def subject_page(subject_id):
    if session.get("role") != "student":
        return redirect("/")

    subject = subjects_collection.find_one({"_id": ObjectId(subject_id)})
    if not subject:
        return "Subject Not Found", 404

    session["study_start_time"] = datetime.now().timestamp()
    session["current_subject"] = subject_id

    notes_data = list(db.fs.files.find({"subject_id": subject_id}))
    notes = [{"_id": str(n["_id"]), "filename": n["filename"]} for n in notes_data]

    return render_template("subject_intro.html", subject=subject, notes=notes)

# ================= NEW: AUTO OPEN FIRST PDF =================
@app.route("/open_pdf/<subject_id>")
def open_pdf(subject_id):
    if session.get("role") != "student":
        return redirect("/")

    subject = subjects_collection.find_one({"_id": ObjectId(subject_id)})
    if not subject:
        return "Subject Not Found", 404

    session["study_start_time"] = datetime.now().timestamp()
    session["current_subject"] = subject_id

    note = db.fs.files.find_one({"subject_id": subject_id})

    if not note:
        return "No PDF uploaded for this subject", 404

    return redirect(url_for("get_note", note_id=str(note["_id"])))

# ================= UPDATE STUDY TIME FUNCTION =================
def update_study_time():
    start_time = session.get("study_start_time")
    subject_id = session.get("current_subject")

    if start_time and subject_id:
        seconds = int(datetime.now().timestamp() - start_time)

        if seconds > 0:
            users.update_one(
                {"username": session["username"]},
                {
                    "$inc": {
                        "total_seconds": seconds,
                        f"subject_seconds.{subject_id}": seconds
                    }
                }
            )

    session.pop("study_start_time", None)
    session.pop("current_subject", None)


@app.route("/submit_quiz_html", methods=["POST"])
def submit_quiz_html():

    if session.get("role") != "student":
        return redirect("/")

    subject_name = request.form.get("subject_name")

    score = 0
    total = 0

    for key in request.form:
        if key == "subject_name":
            continue

        question = questions_collection.find_one({"_id": ObjectId(key)})

        if question:
            total += 1
            selected = request.form.get(key)

            if selected == question["answer"]:
                score += 1

    percentage = round((score / total) * 100, 2) if total > 0 else 0

    quiz_scores_collection.insert_one({
        "username": session["username"],
        "subject": subject_name,
        "score": score,
        "total": total,
        "percentage": percentage,
        "taken_at": datetime.now()
    })

    return redirect("/student")


# ================= END STUDY =================
@app.route("/end_study", methods=["POST"])
def end_study():
    if session.get("role") != "student":
        return redirect("/")
    
    update_study_time()
    return redirect(url_for("student_dashboard"))

# ================= VIEW NOTE =================
@app.route("/notes/<note_id>")
def get_note(note_id):
    try:
        file = fs.get(ObjectId(note_id))
    except:
        return "File not found", 404

    return send_file(
        io.BytesIO(file.read()),
        download_name=file.filename,
        mimetype="application/pdf",
        as_attachment=False
    )

# ================= LOGOUT =================
@app.route("/logout")
def logout():
    if session.get("role") == "student":
        update_study_time()
        
    session.clear()
    return redirect("/")

# ================= RUN =================
if __name__ == "__main__":
    app.run(debug=True)
