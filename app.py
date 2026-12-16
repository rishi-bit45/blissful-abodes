import os
import uuid
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash, session
import boto3
from boto3.dynamodb.conditions import Attr

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key")

AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "")

# Fallback sample data if DynamoDB tables aren't connected yet
FALLBACK_ROOMS = [
    {
        "room_id": "101",
        "room_number": "101",
        "room_type": "Deluxe Ocean Suite",
        "capacity": 2,
        "price": 3500,
        "amenities": "King Bed, Ocean View, Free Wi-Fi, Breakfast",
        "image_url": "https://images.unsplash.com/photo-1611892440504-42a792e24d32?auto=format&fit=crop&w=800&q=80",
        "available": True,
    },
    {
        "room_id": "102",
        "room_number": "102",
        "room_type": "Executive Royal Villa",
        "capacity": 4,
        "price": 6200,
        "amenities": "Private Lounge, Jacuzzi, Wi-Fi, Room Service",
        "image_url": "https://images.unsplash.com/photo-1582719478250-c89cae4dc85b?auto=format&fit=crop&w=800&q=80",
        "available": False,
    },
    {
        "room_id": "103",
        "room_number": "103",
        "room_type": "Cozy Garden Standard",
        "capacity": 2,
        "price": 2400,
        "amenities": "Queen Bed, Garden View, Smart TV, Work Desk",
        "image_url": "https://images.unsplash.com/photo-1590490360182-c33d57733427?auto=format&fit=crop&w=800&q=80",
        "available": True,
    },
]

FALLBACK_USERS = [
    {"user_id": "u1", "name": "Aarav Sharma", "email": "aarav@example.com", "password": "guest123", "role": "GUEST"},
    {"user_id": "u2", "name": "Priya Nair", "email": "priya@example.com", "password": "staff123", "role": "STAFF"},
    {"user_id": "u3", "name": "Admin User", "email": "admin@example.com", "password": "admin123", "role": "ADMIN"},
]

BOOKINGS = []


def get_dynamodb_tables():
    try:
        db = boto3.resource("dynamodb", region_name=AWS_REGION)
        return db.Table("Users"), db.Table("Rooms"), db.Table("Bookings"), True
    except Exception:
        return None, None, None, False


def get_rooms():
    _, rooms_table, _, aws_ok = get_dynamodb_tables()
    if aws_ok:
        try:
            items = rooms_table.scan().get("Items", [])
            if items:
                for r in items:
                    r["price"] = int(r.get("price", r.get("price_per_night", 0)))
                    r["available"] = bool(r.get("available", r.get("status") == "AVAILABLE"))
                return items
        except Exception as e:
            print(f"DynamoDB rooms scan fallback: {e}")
    return FALLBACK_ROOMS


def set_room_availability(room_id, available):
    _, rooms_table, _, aws_ok = get_dynamodb_tables()
    if aws_ok:
        try:
            rooms_table.update_item(
                Key={"room_id": str(room_id)},
                UpdateExpression="SET available = :val",
                ExpressionAttributeValues={":val": available},
            )
        except Exception as e:
            print(f"DynamoDB room update fallback: {e}")
    for r in FALLBACK_ROOMS:
        if str(r["room_id"]) == str(room_id):
            r["available"] = available


def send_sns_alert(subject, message):
    if not SNS_TOPIC_ARN:
        return
    try:
        sns_client = boto3.client("sns", region_name=AWS_REGION)
        sns_client.publish(TopicArn=SNS_TOPIC_ARN, Subject=subject, Message=message)
    except Exception as e:
        print(f"SNS publish error: {e}")


@app.route("/")
def index():
    room_filter = request.args.get("type", "").strip().lower()
    only_available = request.args.get("available", "")
    rooms = get_rooms()

    if room_filter:
        rooms = [r for r in rooms if room_filter in str(r.get("room_type", "")).lower()]
    if only_available == "1":
        rooms = [r for r in rooms if r.get("available")]

    return render_template(
        "rooms.html",
        rooms=rooms,
        room_filter=room_filter,
        only_available=only_available,
    )


@app.route("/rooms", endpoint="rooms.list_rooms")
def list_rooms():
    return redirect(url_for("index", **request.args))


@app.route("/login", methods=["GET", "POST"], endpoint="auth.login")
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        users_table, _, _, aws_ok = get_dynamodb_tables()
        user = None
        if aws_ok:
            try:
                matches = users_table.scan(FilterExpression=Attr("email").eq(email)).get("Items", [])
                if matches and matches[0].get("password") == password:
                    user = matches[0]
            except Exception as e:
                print(f"DynamoDB login fallback: {e}")

        if not user:
            user = next((u for u in FALLBACK_USERS if u["email"] == email and u["password"] == password), None)

        if not user:
            flash("Invalid email or password.", "danger")
            return render_template("login.html")

        session["user_id"] = user["user_id"]
        session["name"] = user["name"]
        session["role"] = str(user["role"]).upper()
        flash(f"Welcome back, {user['name']}!", "success")

        if session["role"] == "ADMIN":
            return redirect(url_for("admin.dashboard"))
        if session["role"] == "STAFF":
            return redirect(url_for("rooms.staff_dashboard"))
        return redirect(url_for("index"))

    return render_template("login.html")


@app.route("/register", endpoint="auth.register")
def register():
    flash("Registration page coming next!", "warning")
    return redirect(url_for("auth.login"))


@app.route("/logout", endpoint="auth.logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/book/<room_id>", methods=["GET", "POST"], endpoint="book_room")
def book_room(room_id):
    if not session.get("user_id"):
        flash("Please log in to book a room.", "warning")
        return redirect(url_for("auth.login"))

    room = next((r for r in get_rooms() if str(r["room_id"]) == str(room_id)), None)
    if not room or not room.get("available"):
        flash("Sorry, this room is not available.", "danger")
        return redirect(url_for("index"))

    if request.method == "POST":
        check_in = request.form.get("check_in", "")
        check_out = request.form.get("check_out", "")
        special_requests = request.form.get("special_requests", "None")

        try:
            nights = (datetime.strptime(check_out, "%Y-%m-%d") - datetime.strptime(check_in, "%Y-%m-%d")).days
        except ValueError:
            flash("Please provide valid check-in and check-out dates.", "danger")
            return render_template("book.html", room=room)

        if nights <= 0:
            flash("Check-out date must be after check-in date.", "danger")
            return render_template("book.html", room=room)

        total_amount = nights * int(room["price"])
        booking_id = f"BA-{str(uuid.uuid4())[:6].upper()}"
        booking_item = {
            "booking_id": booking_id,
            "user_id": session["user_id"],
            "guest_name": session["name"],
            "room_id": str(room["room_id"]),
            "room_number": room["room_number"],
            "check_in": check_in,
            "check_out": check_out,
            "nights": nights,
            "total_amount": total_amount,
            "special_requests": special_requests,
            "status": "Confirmed",
        }

        _, _, bookings_table, aws_ok = get_dynamodb_tables()
        if aws_ok:
            try:
                bookings_table.put_item(Item=booking_item)
            except Exception as e:
                print(f"DynamoDB booking save fallback: {e}")
        BOOKINGS.append(booking_item)
        set_room_availability(room["room_id"], False)

        send_sns_alert(
            subject=f"Booking Confirmed - {booking_id}",
            message=(
                f"Guest: {session['name']}\n"
                f"Booking ID: {booking_id}\n"
                f"Room: {room['room_number']} ({room['room_type']})\n"
                f"Check-in: {check_in} | Check-out: {check_out} ({nights} nights)\n"
                f"Total: Rs.{total_amount}\n"
            ),
        )

        flash(f"Booking {booking_id} confirmed! Total: ₹{total_amount}", "success")
        return redirect(url_for("index"))

    return render_template("book.html", room=room)


@app.route("/bookings/create", methods=["POST"], endpoint="bookings.create_booking")
def create_booking():
    room_id = request.form.get("room_id", "")
    return book_room(room_id)


@app.route("/bookings/my", endpoint="bookings.my_bookings")
def my_bookings():
    if not session.get("user_id"):
        return redirect(url_for("auth.login"))
    user_bookings = [b for b in BOOKINGS if b.get("user_id") == session["user_id"]]
    flash(f"You have {len(user_bookings)} booking(s) in this session.", "info")
    return redirect(url_for("index"))


@app.route("/staff", endpoint="rooms.staff_dashboard")
def staff_dashboard():
    if session.get("role") not in ("STAFF", "ADMIN"):
        flash("Staff or Admin access required.", "danger")
        return redirect(url_for("auth.login"))
    return render_template("dashboard_staff.html", rooms=get_rooms(), bookings=BOOKINGS)


@app.route("/staff/rooms/<room_id>/status", methods=["POST"], endpoint="rooms.update_room_status")
def update_room_status(room_id):
    if session.get("role") not in ("STAFF", "ADMIN"):
        flash("Staff or Admin access required.", "danger")
        return redirect(url_for("auth.login"))
    new_status = request.form.get("status", "AVAILABLE")
    set_room_availability(room_id, new_status == "AVAILABLE")
    flash(f"Room {room_id} status updated to {new_status}.", "success")
    return redirect(url_for("rooms.staff_dashboard"))


@app.route("/admin", endpoint="admin.dashboard")
def admin_dashboard():
    if session.get("role") != "ADMIN":
        flash("Admin access required.", "danger")
        return redirect(url_for("auth.login"))
    rooms = get_rooms()
    stats = {
        "total_rooms": len(rooms),
        "available_rooms": sum(1 for r in rooms if r.get("available")),
        "active_bookings": len(BOOKINGS),
        "total_revenue": sum(int(b.get("total_amount", 0)) for b in BOOKINGS),
    }
    return render_template("dashboard_admin.html", stats=stats, users=FALLBACK_USERS, rooms=rooms)


@app.route("/admin/users/<user_id>/role", methods=["POST"], endpoint="admin.update_user_role")
def update_user_role(user_id):
    if session.get("role") != "ADMIN":
        flash("Admin access required.", "danger")
        return redirect(url_for("auth.login"))
    new_role = request.form.get("role")
    for user in FALLBACK_USERS:
        if user["user_id"] == user_id:
            user["role"] = new_role
            flash(f"{user['name']}'s role updated to {new_role}.", "success")
            break
    return redirect(url_for("admin.dashboard"))


if __name__ == "__main__":
    app.run(debug=True)