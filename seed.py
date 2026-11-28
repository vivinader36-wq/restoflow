from app import app
from models import db, Table, Category, Product, ConfiguracionLocal, User

with app.app_context():
    # Borrar y recrear todas las tablas para evitar conflictos
    db.drop_all()
    db.create_all()
    print("🧹 Base de datos limpia y recreada.")

    # 1. Configuración inicial del comercio
    config = ConfiguracionLocal(
        nombre_comercio="Café Buenos Aires",
        color_primario="#ff6600",
        color_secundario="#333333",
        whatsapp_contacto="5491112345678",
        direccion="Av. Corrientes 1234"
    )
    db.session.add(config)

    # 2. Crear usuario Administrador por defecto
    admin_user = User(username='admin', rol='Admin')
    admin_user.set_password('123456') # Contraseña encriptada correctamente
    db.session.add(admin_user)
    print("✅ Usuario administrador creado (Usuario: admin / Contraseña: 123456)")

    # 3. Crear mesas de prueba (1 al 5)
    for num in range(1, 6):
        mesa = Table(numero=num, estado='Libre')
        db.session.add(mesa)
    print("✅ Mesas creadas (1 al 5).")

    # 4. Crear categorías y productos
    cat_bebidas = Category(nombre="Bebidas", estacion_destino="Barra")
    cat_comidas = Category(nombre="Comidas / Minutas", estacion_destino="Cocina")
    db.session.add_all([cat_bebidas, cat_comidas])
    db.session.commit()

    p1 = Product(nombre="Café Cortado", precio=1800.0, stock=50, category_id=cat_bebidas.id)
    p2 = Product(nombre="Submarino", precio=2200.0, stock=30, category_id=cat_bebidas.id)
    p3 = Product(nombre="Toastie de Jamón y Queso", precio=4500.0, stock=20, category_id=cat_comidas.id)
    p4 = Product(nombre="Medialuna de Manteca", precio=900.0, stock=100, category_id=cat_comidas.id)
    
    db.session.add_all([p1, p2, p3, p4])
    db.session.commit()
    print("🚀 ¡Base de datos sembrada con éxito!")