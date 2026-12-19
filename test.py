import bcrypt
from pydantic import BaseModel, SecretStr


class Credentials(BaseModel):
    password: SecretStr


credentials = Credentials(password="my-secret-password")

password_bytes = credentials.password.get_secret_value().encode("utf-8")
hashed_password = bcrypt.hashpw(password_bytes, bcrypt.gensalt())

print(credentials.password)  # **********
print(hashed_password.decode("utf-8"))

# Later, when checking a submitted password:
submitted_password = "my-secret-password".encode("utf-8")
is_valid = bcrypt.checkpw(submitted_password, hashed_password)
print(is_valid)  # True