from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()

class ConfiguracionLocal(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre_comercio = db.Column(db.String(100), nullable=False)
    direccion = db.Column(db.String(150), nullable=True)
    whatsapp_contacto = db.Column(db.String(50), nullable=False)
    color_primario = db.Column(db.String(20), default='#ff6600')
    color_secundario = db.Column(db.String(20), default='#333333')
    logo_filename = db.Column(db.String(255), nullable=True)
    logo_data = db.Column(db.Text, nullable=True)
    arca_habilitado = db.Column(db.Boolean, default=False)
    arca_entorno = db.Column(db.String(20), default='homologacion')
    arca_cuit = db.Column(db.String(20), nullable=True)
    arca_punto_venta = db.Column(db.Integer, nullable=True)
    arca_condicion_iva = db.Column(db.String(40), nullable=True)
    arca_cert_path = db.Column(db.String(255), nullable=True)
    arca_key_path = db.Column(db.String(255), nullable=True)

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    rol = db.Column(db.String(20), nullable=False) # 'Admin', 'Mozo', 'Cocina', 'Barra', 'Caja'

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Table(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    numero = db.Column(db.Integer, unique=True, nullable=False)
    capacidad = db.Column(db.Integer, nullable=False, default=4)
    estado = db.Column(db.String(20), default='Libre') # 'Libre', 'Ocupada', 'Cobrando'

class Category(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(50), nullable=False)
    estacion_destino = db.Column(db.String(30), nullable=False) # 'Barra', 'Cocina', 'Limpieza'
    products = db.relationship('Product', backref='category', lazy=True)

class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(100), nullable=False)
    precio = db.Column(db.Float, nullable=False, default=0.0)
    stock = db.Column(db.Integer, default=0)
    stock_minimo = db.Column(db.Integer, default=5)
    es_insumo_interno = db.Column(db.Boolean, default=False) # True para limpieza/mantenimiento que no va a la carta
    category_id = db.Column(db.Integer, db.ForeignKey('category.id'), nullable=False)
    imagen = db.Column(db.String(255), nullable=True)
    descripcion = db.Column(db.Text, nullable=True)

    @property
    def bajo_stock(self):
        return (self.stock or 0) <= (self.stock_minimo or 0)

class Comanda(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    mesa_id = db.Column(db.Integer, db.ForeignKey('table.id'), nullable=True)
    mozo_id = db.Column(db.Integer, db.ForeignKey('mozo.id'), nullable=True)
    tipo_pedido = db.Column(db.String(20), nullable=False, default='Salon') # 'Salon', 'Delivery', 'Retiro'
    direccion_entrega = db.Column(db.String(255), nullable=True)
    cliente_nombre = db.Column(db.String(100), nullable=True)
    propina = db.Column(db.Float, default=0.0)
    propina_liquidada = db.Column(db.Boolean, default=False)
    mozo = db.relationship('Mozo', backref=db.backref('comandas', lazy=True))
    cliente_telefono = db.Column(db.String(50), nullable=True)
    estado = db.Column(db.String(20), default='Pendiente')
    cerrado = db.Column(db.Boolean, default=False)
    fecha_creacion = db.Column(db.DateTime, default=db.func.current_timestamp())
    items = db.relationship('ComandaItem', backref='comanda', lazy=True, cascade='all, delete-orphan')

class ComandaItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    comanda_id = db.Column(db.Integer, db.ForeignKey('comanda.id'), nullable=False)
    producto_nombre = db.Column(db.String(100), nullable=False)
    precio_unitario = db.Column(db.Float, nullable=False)
    cantidad = db.Column(db.Integer, default=1)
    estacion = db.Column(db.String(50), nullable=False)
    estado_preparacion = db.Column(db.String(30), default='Pendiente')

class Reserva(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    mesa_id = db.Column(db.Integer, db.ForeignKey('table.id'), nullable=True)
    cliente_nombre = db.Column(db.String(100), nullable=False)
    cliente_telefono = db.Column(db.String(50), nullable=False)
    fecha = db.Column(db.String(20), nullable=False)        # Ej: '2026-11-20'
    hora = db.Column(db.String(10), nullable=False)         # Ej: '21:00'
    personas = db.Column(db.Integer, nullable=False)
    estado = db.Column(db.String(20), default='Confirmada') # 'Confirmada', 'Cancelada', 'Completada'
    fecha_creacion = db.Column(db.DateTime, default=db.func.current_timestamp())

    mesa = db.relationship('Table', backref=db.backref('reservas', lazy=True))

class Mozo(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(100), nullable=False)
    telefono = db.Column(db.String(40), nullable=True)
    activo = db.Column(db.Boolean, default=True, nullable=False)
    fecha_creacion = db.Column(db.DateTime, default=db.func.current_timestamp())


class MovimientoCaja(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    tipo = db.Column(db.String(20), nullable=False)        # 'entrada' o 'gasto'
    medio_pago = db.Column(db.String(20), nullable=False)  # 'efectivo', 'tarjeta', 'transferencia'
    monto = db.Column(db.Float, nullable=False, default=0.0)
    concepto = db.Column(db.String(150), nullable=False)
    comanda_id = db.Column(db.Integer, db.ForeignKey('comanda.id'), nullable=True)
    fecha_creacion = db.Column(db.DateTime, default=db.func.current_timestamp())
    cerrado = db.Column(db.Boolean, default=False)

    comanda = db.relationship('Comanda', backref=db.backref('movimientos_caja', lazy=True))


class CierreCaja(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    fecha_cierre = db.Column(db.String(30), nullable=False)
    total_entradas = db.Column(db.Float, nullable=False, default=0.0)
    total_gastos = db.Column(db.Float, nullable=False, default=0.0)
    balance_neto = db.Column(db.Float, nullable=False, default=0.0)
    total_efectivo = db.Column(db.Float, nullable=False, default=0.0)
    total_tarjeta = db.Column(db.Float, nullable=False, default=0.0)
    total_transferencia = db.Column(db.Float, nullable=False, default=0.0)
    creado_en = db.Column(db.DateTime, default=db.func.current_timestamp())


class ComprobanteArca(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    comanda_id = db.Column(db.Integer, db.ForeignKey('comanda.id'), nullable=True)
    tipo_comprobante = db.Column(db.String(30), nullable=False, default='Factura B')
    punto_venta = db.Column(db.Integer, nullable=False, default=1)
    numero_comprobante = db.Column(db.Integer, nullable=False, default=1)
    cae = db.Column(db.String(30), nullable=True)
    vencimiento_cae = db.Column(db.String(20), nullable=True)
    importe_total = db.Column(db.Float, nullable=False, default=0.0)
    entorno = db.Column(db.String(20), nullable=False, default='homologacion')
    modo_simulacion = db.Column(db.Boolean, default=True)
    estado = db.Column(db.String(20), nullable=False, default='Emitido')
    creado_en = db.Column(db.DateTime, default=db.func.current_timestamp())
