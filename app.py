import re
import unicodedata
from pathlib import Path
from flask import flash, Flask, render_template, request, redirect, url_for, session, send_file, jsonify
from models import db, Table, Product, ConfiguracionLocal, User, Category, Comanda, ComandaItem, Reserva, MovimientoCaja, Mozo, CierreCaja, ComprobanteArca
import os
import sqlite3
import time
import io
import uuid
import qrcode
from datetime import datetime
from werkzeug.utils import secure_filename
app = Flask(__name__)

# Clave secreta necesaria para manejar sesiones de usuario en Flask
app.secret_key = os.environ.get('SECRET_KEY') or 'restoflow_dev_secret_key_cambiar_en_prod'
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['PERMANENT_SESSION_LIFETIME'] = 28800
es_produccion = (
    (os.environ.get('FLASK_ENV') or os.environ.get('APP_ENV') or '').strip().lower() == 'production'
    or (os.environ.get('FLASK_DEBUG') or '').strip().lower() in ('0', 'false', 'no')
)
if es_produccion and not os.environ.get('SECRET_KEY'):
    print("AVISO SEGURIDAD: Configurá la variable de entorno SECRET_KEY en producción.")


# Configuración de base de datos (prioriza DATABASE_URL persistente si existe; usa SQLite local por defecto)
db_url = (os.environ.get('DATABASE_URL') or '').strip()
if db_url.startswith('postgres://'):
    db_url = db_url.replace('postgres://', 'postgresql://', 1)
app.config['SQLALCHEMY_DATABASE_URI'] = db_url or 'sqlite:///gastronomico.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
UPLOAD_FOLDER = os.path.join('static', 'uploads', 'productos')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp', 'gif'}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS
# Inicializar la base de datos con la app
db.init_app(app)

# Crear automáticamente las tablas y datos iniciales si están vacíos
def asegurar_columna_logo_data():
    try:
        from sqlalchemy import inspect, text
        insp = inspect(db.engine)
        if 'configuracion_local' in insp.get_table_names():
            cols = {c['name'] for c in insp.get_columns('configuracion_local')}
            if 'logo_data' not in cols:
                with db.engine.begin() as conn:
                    conn.execute(text("ALTER TABLE configuracion_local ADD COLUMN logo_data TEXT"))
    except Exception:
        pass

with app.app_context():
    db.create_all()
    asegurar_columna_logo_data()
    if db.engine.dialect.name == 'sqlite':
        cols_table = [row[1] for row in db.session.execute(db.text("PRAGMA table_info('table')")).fetchall()]
        if 'capacidad' not in cols_table:
            db.session.execute(db.text('ALTER TABLE "table" ADD COLUMN capacidad INTEGER NOT NULL DEFAULT 4'))
            db.session.commit()

    if Category.query.count() == 0:
        categorias_iniciales = [
            Category(nombre='Cocina', estacion_destino='Cocina'),
            Category(nombre='Barra', estacion_destino='Barra'),
            Category(nombre='Cafetería', estacion_destino='Cafetería'),
            Category(nombre='Limpieza y Mantenimiento', estacion_destino='Limpieza'),
        ]
        db.session.add_all(categorias_iniciales)
        db.session.commit()

    if Category.query.count() == 0:
        categorias_iniciales = [
            Category(nombre='Cocina', estacion_destino='Cocina'),
            Category(nombre='Barra', estacion_destino='Barra'),
        Category(nombre='Cafeter?a', estacion_destino='Cafeter?a'),
            Category(nombre='Limpieza y Mantenimiento', estacion_destino='Limpieza'),
        ]
        db.session.add_all(categorias_iniciales)
        db.session.commit()

    if Table.query.count() == 0:
        mesas_iniciales = [
            Table(numero=i, estado='Libre') for i in range(1, 9)
        ]
        db.session.add_all(mesas_iniciales)
        db.session.commit()


@app.route('/')
def index():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    config = ConfiguracionLocal.query.first()
    mesas = Table.query.all()
    productos = Product.query.filter_by(es_insumo_interno=False)
    current_user = User.query.get(session['user_id'])
    deliveries_activos = Comanda.query.filter(
        Comanda.tipo_pedido == 'Delivery',
        Comanda.estado != 'Entregado'
    ).order_by(Comanda.fecha_creacion.desc()).all()
    cantidad_deliveries = len(deliveries_activos)
    retiros_activos = Comanda.query.filter(
        Comanda.tipo_pedido == 'Retiro',
        Comanda.estado != 'Entregado'
    ).order_by(Comanda.fecha_creacion.desc()).all()
    cantidad_retiros = len(retiros_activos)
    reservas_activas = Reserva.query.filter_by(estado='Confirmada').order_by(
        Reserva.fecha.asc(),
        Reserva.hora.asc()
    ).all()
    cantidad_reservas = len(reservas_activas)
    link_reservas = url_for('reservas_web', _external=True)
    slug_negocio = getattr(config, 'slug', None) or generar_slug_negocio(config.nombre_comercio if config else 'negocio')
    link_carta = url_for('carta_slug', slug=slug_negocio, _external=True)

    mozos_por_mesa = {}
    for m in mesas:
        cmd = Comanda.query.filter_by(mesa_id=m.id, estado='Pendiente').order_by(Comanda.id.desc()).first()
        if cmd and cmd.mozo_id:
            mz = Mozo.query.get(cmd.mozo_id)
            if mz:
                mozos_por_mesa[m.id] = mz.nombre

    return render_template(
        'index.html',
        config=config,
        mesas=mesas,
        productos=productos,
        current_user=current_user,
        deliveries_activos=deliveries_activos,
        cantidad_deliveries=cantidad_deliveries,
        retiros_activos=retiros_activos,
        cantidad_retiros=cantidad_retiros,
        reservas_activas=reservas_activas,
        cantidad_reservas=cantidad_reservas,
        link_reservas=link_reservas,
        link_carta=link_carta,
        mozos_por_mesa=mozos_por_mesa
    )


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')

        user = User.query.filter_by(username=username).first()

        ahora = time.time()
        bloqueado_hasta = session.get('login_bloqueado_hasta', 0)
        if bloqueado_hasta and ahora < bloqueado_hasta:
            restante = int(bloqueado_hasta - ahora) + 1
            return f"Demasiados intentos fallidos. Esperá {restante} segundos. <a href='/login'>Volver a intentar</a>", 429

        if user and user.check_password(password):
            session.pop('login_intentos', None)
            session.pop('login_bloqueado_hasta', None)
            session.permanent = True
            session['user_id'] = user.id
            session['user_rol'] = user.rol
            return redirect(url_for('index'))
        else:
            intentos = int(session.get('login_intentos', 0)) + 1
            session['login_intentos'] = intentos
            if intentos >= 5:
                session['login_bloqueado_hasta'] = ahora + 60
                session['login_intentos'] = 0
            return "Credenciales inválidas. <a href='/login'>Volver a intentar</a>", 401

    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))





def buscar_mesa_disponible_para_reserva(fecha_str, hora_str, personas):
    try:
        hora_solicitada = datetime.strptime(hora_str, "%H:%M")
    except ValueError:
        return None

    mesas_ordenadas = Table.query.order_by(Table.capacidad.asc(), Table.numero.asc()).all()
    if not mesas_ordenadas:
        return None

    reservas_misma_fecha = Reserva.query.filter_by(fecha=fecha_str, estado='Confirmada').all()
    mesas_ocupadas_ids = set()

    for r in reservas_misma_fecha:
        try:
            hora_r = datetime.strptime(r.hora, "%H:%M")
        except ValueError:
            continue
        if abs((hora_solicitada - hora_r).total_seconds()) < 7200 and r.mesa_id:
            mesas_ocupadas_ids.add(r.mesa_id)

    for mesa in mesas_ordenadas:
        if mesa.id not in mesas_ocupadas_ids and (mesa.capacidad or 0) >= personas:
            return mesa

    return None
def buscar_mesas_combinadas_para_reserva(fecha_str, hora_str, personas):
    try:
        hora_solicitada = datetime.strptime(hora_str, "%H:%M")
    except ValueError:
        return []

    mesas_ordenadas = Table.query.order_by(Table.capacidad.asc(), Table.numero.asc()).all()
    if not mesas_ordenadas:
        return []

    reservas_misma_fecha = Reserva.query.filter_by(fecha=fecha_str, estado='Confirmada').all()
    mesas_ocupadas_ids = set()

    for r in reservas_misma_fecha:
        try:
            hora_r = datetime.strptime(r.hora, "%H:%M")
        except ValueError:
            continue
        if abs((hora_solicitada - hora_r).total_seconds()) < 7200 and r.mesa_id:
            mesas_ocupadas_ids.add(r.mesa_id)

    libres = [m for m in mesas_ordenadas if m.id not in mesas_ocupadas_ids]
    if not libres:
        return []

    # 1) Si alcanza una sola mesa libre, devolver esa sola
    for mesa in libres:
        if (mesa.capacidad or 0) >= personas:
            return [mesa]

    # 2) Si no alcanza una sola, sumar mesas libres en esa franja horaria
    combinadas = []
    capacidad_total = 0
    for mesa in libres:
        combinadas.append(mesa)
        capacidad_total += (mesa.capacidad or 0)
        if capacidad_total >= personas:
            return combinadas

    return []

@app.route('/reservas', methods=['GET', 'POST'])
def reservas_web():
    config = ConfiguracionLocal.query.first()
    link_reservas = url_for('reservas_web', _external=True)
    mensaje = None
    tipo_alerta = 'info'
    reserva_creada = None

    if request.method == 'POST':
        cliente_nombre = (request.form.get('cliente_nombre') or '').strip()
        cliente_telefono = (request.form.get('cliente_telefono') or '').strip()
        fecha = (request.form.get('fecha') or '').strip()
        hora = (request.form.get('hora') or '').strip()
        personas_raw = (request.form.get('personas') or '').strip()

        if not cliente_nombre or not cliente_telefono or not fecha or not hora or not personas_raw.isdigit():
            mensaje = "Por favor completá todos los campos correctamente."
            tipo_alerta = 'danger'
        else:
            personas = int(personas_raw)
            if personas <= 0:
                mensaje = "La cantidad de personas debe ser al menos 1."
                tipo_alerta = 'danger'
            else:
                mesas_asignadas = buscar_mesas_combinadas_para_reserva(fecha, hora, personas)
            if not mesas_asignadas:
                mensaje = "No hay lugar disponible para esa fecha, horario o cantidad de personas. Probá con otro horario."
                tipo_alerta = 'warning'
            else:
                mesa_principal = mesas_asignadas[0]
                nueva_reserva = Reserva(
                    mesa_id=mesa_principal.id,
                    cliente_nombre=cliente_nombre,
                    cliente_telefono=cliente_telefono,
                    fecha=fecha,
                    hora=hora,
                    personas=personas,
                    estado='Confirmada'
                )
                db.session.add(nueva_reserva)
                db.session.commit()
                reserva_creada = nueva_reserva
                if len(mesas_asignadas) > 1:
                    numeros_mesas = " + ".join(f"Mesa {m.numero}" for m in mesas_asignadas)
                    mensaje = f"¡Reserva confirmada! Te asignamos {numeros_mesas} (combinadas) para {personas} {'persona' if personas == 1 else 'personas'}."
                else:
                    mensaje = f"¡Reserva confirmada! Te asignamos la Mesa {mesa_principal.numero} para {personas} {'persona' if personas == 1 else 'personas'}."
                tipo_alerta = 'success'

    return render_template(
        'reservas.html',
        config=config,
        link_reservas=link_reservas,
        mensaje=mensaje,
        tipo_alerta=tipo_alerta,
        reserva_creada=reserva_creada
    )


@app.route('/reservas/<int:reserva_id>/estado', methods=['POST'])
def actualizar_estado_reserva(reserva_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    reserva = Reserva.query.get_or_404(reserva_id)
    nuevo_estado = (request.form.get('estado') or '').strip()
    if nuevo_estado:
        reserva.estado = nuevo_estado
    elif 'completar' in request.form:
        reserva.estado = 'Completada'
    elif 'cancelar' in request.form:
        reserva.estado = 'Cancelada'

    if reserva.estado in ('Completada', 'Cancelada'):
        if hasattr(reserva, 'mesa') and reserva.mesa:
            reserva.mesa.estado = 'Libre'
        if hasattr(reserva, 'mesas') and reserva.mesas:
            for m in reserva.mesas:
                m.estado = 'Libre'

    db.session.commit()
    return redirect(url_for('index'))

def capacidad_por_defecto_segun_indice(indice_uno_based, total_mesas):
        if total_mesas <= 2:
            return 4
        limite_chicas = max(1, round(total_mesas * 0.25))
        limite_medianas = max(limite_chicas + 1, round(total_mesas * 0.80))
        if indice_uno_based <= limite_chicas:
            return 2
        if indice_uno_based <= limite_medianas:
            return 4
        return 6





@app.route('/configurar', methods=['POST'])
def configurar():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    if not tiene_rol('Admin'):
        return "Acceso restringido para tu rol.", 403

    config = ConfiguracionLocal.query.first()
    if not config:
        config = ConfiguracionLocal()
        db.session.add(config)
    config.nombre_comercio = (request.form.get('nombre_comercio') or '').strip() or None
    config.direccion = (request.form.get('direccion') or '').strip() or None
    config.whatsapp_contacto = (request.form.get('whatsapp_contacto') or '').strip() or None
    config.color_primario = (request.form.get('color_primario') or '').strip() or '#38bdf8'
    setattr(config, 'slug', generar_slug_negocio(config.nombre_comercio or 'negocio'))
    archivo_logo = request.files.get('logo_local')
    if archivo_logo and archivo_logo.filename:
        from werkzeug.utils import secure_filename
        import uuid
        ext = Path(secure_filename(archivo_logo.filename)).suffix.lower()
        if ext in {'.png', '.jpg', '.jpeg', '.webp', '.gif'}:
            carpeta_logo = Path(app.config.get('UPLOAD_FOLDER', 'static/uploads'))
            carpeta_logo.mkdir(parents=True, exist_ok=True)
            import base64
            mime_map = {
                '.png': 'image/png',
                '.jpg': 'image/jpeg',
                '.jpeg': 'image/jpeg',
                '.webp': 'image/webp',
                '.gif': 'image/gif',
            }
            archivo_logo.stream.seek(0)
            raw_bytes = archivo_logo.read()
            if raw_bytes:
                b64 = base64.b64encode(raw_bytes).decode('ascii')
                config.logo_data = f"data:{mime_map.get(ext, 'image/png')};base64,{b64}"
            nombre_logo = f"logo_{uuid.uuid4().hex[:10]}{ext}"
            archivo_logo.save(str(carpeta_logo / nombre_logo))
            config.logo_filename = nombre_logo

    cantidad_mesas_raw = (request.form.get('cantidad_mesas') or '').strip()
    capacidad_raw = (request.form.get('capacidad_mesas') or '').strip()

    if cantidad_mesas_raw.isdigit():
        objetivo = int(cantidad_mesas_raw)
        capacidad_val = int(capacidad_raw) if capacidad_raw.isdigit() and int(capacidad_raw) > 0 else 4

        if objetivo >= 0:
            mesas_actuales = Table.query.order_by(Table.numero.asc()).all()
            if capacidad_raw.isdigit() and int(capacidad_raw) > 0:
                for m in mesas_actuales:
                    m.capacidad = capacidad_val
            else:
                for idx, m in enumerate(mesas_actuales, start=1):
                    m.capacidad = capacidad_por_defecto_segun_indice(idx, objetivo)

            if len(mesas_actuales) > objetivo:
                sobrantes = list(reversed(mesas_actuales))[:len(mesas_actuales) - objetivo]
                for m in sobrantes:
                    if m.estado == 'Libre':
                        db.session.delete(m)

            mesas_restantes = Table.query.order_by(Table.numero.asc()).all()
            siguiente_num = max([m.numero for m in mesas_restantes], default=0) + 1
            while len(Table.query.all()) < objetivo:
                cap_mesa = capacidad_val if (capacidad_raw.isdigit() and int(capacidad_raw) > 0) else capacidad_por_defecto_segun_indice(siguiente_num, objetivo)
                db.session.add(Table(numero=siguiente_num, capacidad=cap_mesa, estado='Libre'))
                siguiente_num += 1

        if config:
            setattr(config, 'arca_habilitado', bool(request.form.get('arca_habilitado')))
            ent = (request.form.get('arca_entorno') or 'homologacion').strip().lower()
            setattr(config, 'arca_entorno', ent if ent in ('homologacion', 'produccion') else 'homologacion')
            cuit_limpio = re.sub(r'\D', '', request.form.get('arca_cuit') or '')
            setattr(config, 'arca_cuit', cuit_limpio or None)
            pv_raw = (request.form.get('arca_punto_venta') or '').strip()
            setattr(config, 'arca_punto_venta', int(pv_raw) if pv_raw.isdigit() else None)
            iva_raw = (request.form.get('arca_condicion_iva') or '').strip()
            setattr(config, 'arca_condicion_iva', iva_raw or None)
            cert_raw = (request.form.get('arca_cert_path') or '').strip()
            key_raw = (request.form.get('arca_key_path') or '').strip()
            if cert_raw:
                setattr(config, 'arca_cert_path', cert_raw)
            if key_raw:
                setattr(config, 'arca_key_path', key_raw)
    db.session.commit()
    return redirect(url_for('index'))

@app.route('/productos', methods=['GET', 'POST'])
def gestionar_productos():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    if request.method == 'POST':
        nombre = request.form.get('nombre')
        precio = float(request.form.get('precio', 0))
        category_id = request.form.get('category_id')
        archivo_imagen = request.files.get('imagen')
        nombre_imagen = None
        descripcion = request.form.get('descripcion', '').strip()
        if archivo_imagen and archivo_imagen.filename and allowed_file(archivo_imagen.filename):
            ext = archivo_imagen.filename.rsplit('.', 1)[1].lower()
            nombre_imagen = f"{uuid.uuid4().hex}.{ext}"
            os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
            archivo_imagen.save(os.path.join(app.config['UPLOAD_FOLDER'], nombre_imagen))
        nuevo_producto = Product(
            nombre=nombre,
            precio=precio,
            stock=0,
            stock_minimo=5,
            es_insumo_interno=False,
            category_id=int(category_id) if category_id else None,
            imagen=nombre_imagen,
            descripcion=descripcion or None,
        )
        
        
        db.session.add(nuevo_producto)
        db.session.commit()
        return redirect(url_for('gestionar_productos'))

    config = ConfiguracionLocal.query.first()
    productos = Product.query.filter_by(es_insumo_interno=False).all()
    categorias = [
        cat for cat in Category.query.all()
        if (cat.estacion_destino or '').lower() != 'limpieza'
        and 'limpieza' not in (cat.nombre or '').lower()
    ]
    current_user = User.query.get(session['user_id'])

    return render_template(
        'productos.html',
        config=config,
        productos=productos,
        categorias=categorias,
        current_user=current_user
    )


@app.route('/productos/<int:producto_id>/eliminar', methods=['POST'])
def eliminar_producto(producto_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    producto = Product.query.get_or_404(producto_id)
    db.session.delete(producto)
    db.session.commit()

    return redirect(url_for('gestionar_productos'))


@app.route('/mesa/<int:mesa_id>')
def mesa_detalle(mesa_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    config = ConfiguracionLocal.query.first()
    mesa = Table.query.get_or_404(mesa_id)
    productos = Product.query.filter_by(es_insumo_interno=False).all()
    current_user = User.query.get(session['user_id'])

    comanda = Comanda.query.filter_by(mesa_id=mesa_id, estado='Pendiente').first()

    mozos = Mozo.query.filter_by(activo=True).order_by(Mozo.nombre.asc()).all()

    return render_template(
        'mesa_detalle.html',
        config=config,
        mesa=mesa,
        productos=productos,
        current_user=current_user,
        comanda=comanda,
        mozos=mozos
    )


@app.route('/mesa/<int:mesa_id>/ocupar', methods=['POST'])
def cambiar_estado_mesa(mesa_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    mesa = Table.query.get_or_404(mesa_id)
    nuevo_estado = request.form.get('estado')

    if nuevo_estado in ['Libre', 'Ocupada', 'Cobrando']:
        mesa.estado = nuevo_estado
        db.session.add(mesa)
        db.session.commit()

    return redirect(url_for('mesa_detalle', mesa_id=mesa_id))


@app.route('/mesa/<int:mesa_id>/agregar_item', methods=['POST'])
def agregar_item_mesa(mesa_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    producto_id = request.form.get('producto_id')
    producto = Product.query.get_or_404(producto_id)
    mesa = Table.query.get_or_404(mesa_id)

    if mesa.estado == 'Libre':
        mesa.estado = 'Ocupada'
        db.session.add(mesa)

    comanda = Comanda.query.filter_by(mesa_id=mesa_id, estado='Pendiente').first()

    if not comanda:
        comanda = Comanda(mesa_id=mesa_id, estado='Pendiente')
        db.session.add(comanda)
        db.session.commit()

    estacion = 'General'
    try:
        if hasattr(producto, 'category') and producto.category:
            estacion = getattr(producto.category, 'estacion_destino', 'General') or 'General'
        elif hasattr(producto, 'categoria') and producto.categoria:
            estacion = getattr(producto.categoria, 'estacion_destino', 'General') or 'General'
    except Exception:
        estacion = 'General'

    nuevo_item = ComandaItem(
        comanda_id=comanda.id,
        producto_nombre=producto.nombre,
        precio_unitario=producto.precio,
        cantidad=1,
        estacion=estacion,
        estado_preparacion='Pendiente'
    )
    db.session.add(nuevo_item)
    db.session.commit()

    return redirect(url_for('mesa_detalle', mesa_id=mesa_id))


@app.route('/mesa/<int:mesa_id>/imprimir')
def imprimir_comanda(mesa_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    config = ConfiguracionLocal.query.first()
    mesa = Table.query.get_or_404(mesa_id)
    comanda = Comanda.query.filter_by(mesa_id=mesa_id, estado='Pendiente').first()

    return render_template('imprimir_ticket.html', config=config, mesa=mesa, comanda=comanda)


@app.route('/mesa/<int:mesa_id>/cobrar', methods=['POST'])
def cobrar_mesa(mesa_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    mesa = Table.query.get_or_404(mesa_id)
    comanda = Comanda.query.filter_by(mesa_id=mesa_id, estado='Pendiente').first()

    if comanda:
        total_cobrado = sum(
            (item.precio_unitario or 0.0) * (item.cantidad or 1)
            for item in (comanda.items or [])
        )
        medio_pago = (request.form.get('medio_pago') or 'efectivo').strip().lower()
        if medio_pago not in ('efectivo', 'tarjeta', 'transferencia'):
            medio_pago = 'efectivo'

        propina_raw = (request.form.get('propina') or '0').replace(',', '.').strip()
        try:
            propina_val = max(0.0, float(propina_raw))
        except ValueError:
            propina_val = 0.0

        mozo_form_raw = (request.form.get('mozo_id') or '').strip()
        mozo_form_id = int(mozo_form_raw) if mozo_form_raw.isdigit() else None
        pendientes = Comanda.query.filter_by(mesa_id=mesa_id, estado='Pendiente').all()
        mozo_mesa_id = mozo_form_id or getattr(comanda, 'mozo_id', None) or next((c.mozo_id for c in pendientes if getattr(c, 'mozo_id', None)), None)
        primera_comanda = True
        for c_pend in pendientes:
            c_pend.estado = 'Cobrada'
            if mozo_mesa_id and not getattr(c_pend, 'mozo_id', None):
                c_pend.mozo_id = mozo_mesa_id
            c_pend.propina = propina_val if primera_comanda else 0.0
            primera_comanda = False
            db.session.add(c_pend)

        ya_registrado = MovimientoCaja.query.filter_by(comanda_id=comanda.id).first()
        if total_cobrado > 0 and not ya_registrado:
            nombre_mesa = getattr(mesa, 'nombre', None) or f"Mesa {mesa.id}"
            mov = MovimientoCaja(
                tipo='entrada',
                medio_pago=medio_pago,
                monto=float(total_cobrado),
                concepto=f"Cobro {nombre_mesa}",
                comanda_id=comanda.id
            )
            db.session.add(mov)

    mesa.estado = 'Libre'
    db.session.add(mesa)
    db.session.commit()

    return redirect(url_for('index'))

@app.route('/inventario')
def inventario():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    filtro_area = request.args.get('area', 'Todos')
    config = ConfiguracionLocal.query.first()
    current_user = User.query.get(session['user_id'])
    categorias = Category.query.all()

    query = Product.query.filter_by(es_insumo_interno=True).outerjoin(Category)
    if filtro_area and filtro_area != 'Todos':
        query = query.filter(
            (Category.estacion_destino == filtro_area) |
            (Category.nombre.ilike(f"%{filtro_area}%"))
        )

    items = query.order_by(Product.nombre.asc()).all()
    insumos_internos = Product.query.filter_by(es_insumo_interno=True).all()
    alertas_bajo_stock = [item for item in insumos_internos if item.bajo_stock]

    return render_template(
        'inventario.html',
        config=config,
        current_user=current_user,
        items=items,
        categorias=categorias,
        filtro_area=filtro_area,
        alertas_bajo_stock=alertas_bajo_stock
    )


@app.route('/inventario/nuevo-insumo', methods=['POST'])
@app.route('/inventario/nuevo', methods=['POST'])
def nuevo_insumo_inventario():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    nombre = (request.form.get('nombre') or '').strip()
    category_id = request.form.get('category_id')
    stock = max(0, int(request.form.get('stock', 0) or 0))
    stock_minimo = max(0, int(request.form.get('stock_minimo', 0) or 0))
    precio = float(request.form.get('precio', 0) or 0)

    if not nombre or not category_id:
        return redirect(url_for('inventario'))

    nuevo_item = Product(
        nombre=nombre,
        precio=precio,
        stock=stock,
        stock_minimo=stock_minimo,
        es_insumo_interno=True,
        category_id=int(category_id)
    )
    db.session.add(nuevo_item)
    db.session.commit()

    return redirect(url_for('inventario'))


@app.route('/inventario/<int:producto_id>/actualizar', methods=['POST'])
def actualizar_stock_manual(producto_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    item = Product.query.get_or_404(producto_id)
    accion = request.form.get('accion', 'set')

    if accion == 'sumar':
        cantidad = int(request.form.get('cantidad_sumar', 0) or 0)
        item.stock = max(0, (item.stock or 0) + cantidad)
    else:
        nuevo_stock = int(request.form.get('stock', item.stock or 0) or 0)
        nuevo_minimo = int(request.form.get('stock_minimo', item.stock_minimo or 5) or 0)
        item.stock = max(0, nuevo_stock)
        item.stock_minimo = max(0, nuevo_minimo)

    db.session.commit()
    return redirect(url_for('inventario', area=request.form.get('filtro_area', 'Todos')))


@app.route('/pantalla/<estacion>')
def pantalla_estacion(estacion):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    import unicodedata
    est_norm = ''.join(
        c for c in unicodedata.normalize('NFD', (estacion or '').strip().lower())
        if unicodedata.category(c) != 'Mn'
    )
    mapa_estaciones = {
        'cocina': 'Cocina',
        'barra': 'Barra',
        'cafeteria': 'Cafetería',
    }
    estacion_limpia = mapa_estaciones.get(est_norm, 'Cocina')

    config = ConfiguracionLocal.query.first()
    current_user = User.query.get(session['user_id'])

    comandas_pendientes = Comanda.query.filter_by(estado='Pendiente').all()
    comanda_ids = [c.id for c in comandas_pendientes]

    items_activos = []
    if comanda_ids:
        items_activos = (
            ComandaItem.query
            .filter(
                ComandaItem.comanda_id.in_(comanda_ids),
                ComandaItem.estacion.ilike(estacion_limpia)
            )
            .order_by(ComandaItem.id.asc())
            .all()
        )

    tarjetas_comandas = []
    for comanda in comandas_pendientes:
        items_de_comanda = [
            i for i in items_activos
            if i.comanda_id == comanda.id and getattr(i, 'estado_preparacion', 'Pendiente') != 'Listo'
        ]
        if items_de_comanda:
            mesa = Table.query.get(comanda.mesa_id)
            tarjetas_comandas.append({
            'comanda': comanda,
                'mesa': mesa,
                'productos_estacion': items_de_comanda
            })

    return render_template(
        'pantalla_estacion.html',
        config=config,
        current_user=current_user,
        estacion=estacion_limpia,
        tarjetas_comandas=tarjetas_comandas
    )


@app.route('/comanda-item/<int:item_id>/estado', methods=['POST'])
def cambiar_estado_item(item_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    item = ComandaItem.query.get_or_404(item_id)
    nuevo_estado = request.form.get('estado', 'Pendiente')
    estacion_retorno = request.form.get('estacion', item.estacion or 'Cocina')

    if nuevo_estado in ['Pendiente', 'En preparación', 'Listo']:
        if hasattr(item, 'estado_preparacion'):
            item.estado_preparacion = nuevo_estado
            db.session.commit()

    return redirect(url_for('pantalla_estacion', estacion=estacion_retorno))


def generar_slug_negocio(nombre):
    base = unicodedata.normalize("NFKD", nombre or "negocio").encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", base).strip("-")
    return slug or "negocio"

@app.route('/carta')
def carta_qr():
    config = ConfiguracionLocal.query.first()
    categorias = Category.query.all()
    productos = Product.query.filter_by(es_insumo_interno=False).order_by(Product.nombre.asc()).all()
    return render_template(
        'carta_qr.html',
        config=config,
        categorias=categorias,
        productos=productos
    )

@app.route('/c/<slug>')
def carta_slug(slug):
    config = ConfiguracionLocal.query.first()
    slug_actual = getattr(config, 'slug', None) or generar_slug_negocio(config.nombre_comercio if config else 'negocio')
    if config and slug != slug_actual:
        return redirect(url_for('carta_slug', slug=slug_actual))
    return render_template(
        'carta_qr.html',
        config=config,
        categorias=Category.query.all(),
        productos=Product.query.filter_by(es_insumo_interno=False).order_by(Product.nombre.asc()).all()
    )

@app.route('/carta/confirmar', methods=['POST'])
def confirmar_pedido_carta():
    data = request.get_json(silent=True) or {}
    items_data = data.get('items') or []
    tipo_pedido = (data.get('tipo_pedido') or 'Retiro').strip()
    direccion_entrega = (data.get('direccion_entrega') or '').strip()
    cliente_nombre = (data.get('cliente_nombre') or '').strip()
    cliente_telefono = (data.get('cliente_telefono') or '').strip()

    if tipo_pedido not in ('Delivery', 'Retiro', 'Salon'):
        tipo_pedido = 'Retiro'

    if tipo_pedido == 'Delivery' and not direccion_entrega:
        return jsonify({'ok': False, 'error': 'Ingresá la dirección de entrega para el delivery.'}), 400

    if not items_data:
        return jsonify({'ok': False, 'error': 'El pedido no tiene productos.'}), 400

    mesa_asignada_id = None
    if tipo_pedido == 'Salon' and cliente_nombre:
        m_num = re.search(r'\d+', cliente_nombre)
        if m_num:
            num_mesa = int(m_num.group(0))
            mesa_obj = Table.query.filter_by(numero=num_mesa).first()
            if not mesa_obj:
                mesa_obj = Table.query.filter(Table.numero.isnot(None)).filter(
                    db.cast(Table.numero, db.String) == str(num_mesa)
                ).first()
            if mesa_obj:
                mesa_asignada_id = mesa_obj.id
                if mesa_obj.estado == 'Libre':
                    mesa_obj.estado = 'Ocupada'
                    db.session.add(mesa_obj)

    comanda = Comanda(
        mesa_id=mesa_asignada_id,
        tipo_pedido=tipo_pedido,
        direccion_entrega=direccion_entrega if tipo_pedido == 'Delivery' else None,
        cliente_nombre=cliente_nombre or None,
        cliente_telefono=cliente_telefono or None,
        estado='Pendiente'
    )
    db.session.add(comanda)
    db.session.flush()

    agregados = 0
    for item in items_data:
        prod_id = item.get('id')
        cantidad = int(item.get('cantidad') or 0)
        if not prod_id or cantidad <= 0:
            continue

        producto = Product.query.get(prod_id)
        if not producto:
            continue

        estacion = producto.category.estacion_destino if producto.category else 'Cocina'
        comanda_item = ComandaItem(
            comanda_id=comanda.id,
            producto_nombre=producto.nombre,
            precio_unitario=float(producto.precio),
            cantidad=cantidad,
            estacion=estacion,
            estado_preparacion='Pendiente'
        )
        db.session.add(comanda_item)
        agregados += 1

    if agregados == 0:
        db.session.rollback()
        return jsonify({'ok': False, 'error': 'No se encontraron productos válidos.'}), 400

    db.session.commit()
    return jsonify({
        'ok': True,
        'comanda_id': comanda.id,
        'tipo_pedido': comanda.tipo_pedido
    })

@app.route('/carta/qr')
def generar_qr_carta():
    url_carta = url_for('carta_qr', _external=True)
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4,
    )
    qr.add_data(url_carta)
    qr.make(fit=True)

    img = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    buffer.seek(0)
    return send_file(buffer, mimetype='image/png')
@app.route('/comanda/<int:comanda_id>/estado', methods=['POST'])
def actualizar_estado_comanda(comanda_id):
    comanda = Comanda.query.get_or_404(comanda_id)
    nuevo_estado = (request.form.get('estado') or '').strip()

    if nuevo_estado in ('Pendiente', 'Listo', 'Entregado'):
        comanda.estado = nuevo_estado
        if nuevo_estado == 'Listo':
            for item in comanda.items:
                item.estado_preparacion = 'Listo'
        db.session.commit()

    return redirect(url_for('index'))

@app.route('/caja', methods=['GET', 'POST'])
def gestionar_caja():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    db.create_all()

    if request.method == 'POST':
        tipo = (request.form.get('tipo') or '').strip().lower()
        medio_pago = (request.form.get('medio_pago') or '').strip().lower()
        concepto = (request.form.get('concepto') or '').strip()
        monto_raw = (request.form.get('monto') or '0').replace(',', '.').strip()

        try:
            monto = float(monto_raw)
        except ValueError:
            monto = 0.0

        if tipo in ('entrada', 'gasto') and medio_pago in ('efectivo', 'tarjeta', 'transferencia') and monto > 0 and concepto:
            mov = MovimientoCaja(
                tipo=tipo,
                medio_pago=medio_pago,
                monto=monto,
                concepto=concepto
            )
            db.session.add(mov)
            db.session.commit()

        return redirect(url_for('gestionar_caja'))

    todos_movimientos = MovimientoCaja.query.order_by(MovimientoCaja.fecha_creacion.desc(), MovimientoCaja.id.desc()).all()
    movimientos = [m for m in todos_movimientos if not bool(getattr(m, 'cerrado', False))]
    cierres_caja = CierreCaja.query.order_by(CierreCaja.id.desc()).all()

    total_entradas = sum(m.monto for m in movimientos if m.tipo == 'entrada')
    total_gastos = sum(m.monto for m in movimientos if m.tipo == 'gasto')
    balance_neto = total_entradas - total_gastos

    medios = ('efectivo', 'tarjeta', 'transferencia')
    balance_por_medio = {}
    for medio in medios:
        ent = sum(m.monto for m in movimientos if m.tipo == 'entrada' and m.medio_pago == medio)
        gas = sum(m.monto for m in movimientos if m.tipo == 'gasto' and m.medio_pago == medio)
        balance_por_medio[medio] = {
            'entradas': ent,
            'gastos': gas,
            'neto': ent - gas
        }

    config = ConfiguracionLocal.query.first() if 'ConfiguracionLocal' in globals() else None

    return render_template(
        'caja.html',
        config=config,
        movimientos=movimientos,
        total_entradas=total_entradas,
        total_gastos=total_gastos,
        balance_neto=balance_neto,
        balance_por_medio=balance_por_medio,
        cierres_caja=cierres_caja
    )



@app.route('/mozos', methods=['GET', 'POST'])
def mozos():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    if request.method == 'POST':
        nombre = (request.form.get('nombre') or '').strip()
        telefono = (request.form.get('telefono') or '').strip()
        if nombre:
            nuevo = Mozo(nombre=nombre, telefono=telefono or None, activo=True)
            db.session.add(nuevo)
            db.session.commit()
        return redirect(url_for('mozos'))
    lista_mozos = Mozo.query.order_by(Mozo.activo.desc(), Mozo.nombre.asc()).all()
    config = ConfiguracionLocal.query.first() if 'ConfiguracionLocal' in globals() else None
    propinas_por_mozo = {}
    for mz in lista_mozos:
        propinas_por_mozo[mz.id] = sum(
            float(c.propina or 0.0)
            for c in Comanda.query.filter_by(mozo_id=mz.id, estado='Cobrada').all() if not getattr(c, 'propina_liquidada', False)
        )
    return render_template('mozos.html', mozos=lista_mozos, propinas_por_mozo=propinas_por_mozo, config=config)


@app.route('/mozos/<int:mozo_id>/toggle', methods=['POST'])
def toggle_mozo(mozo_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    mozo = Mozo.query.get_or_404(mozo_id)
    mozo.activo = not mozo.activo
    if mozo.activo:
        for c in Comanda.query.filter_by(mozo_id=mozo.id, estado='Cobrada').all():
            if not getattr(c, 'propina_liquidada', False):
                c.propina_liquidada = True
                db.session.add(c)
    db.session.commit()
    return redirect(url_for('mozos'))


@app.route('/mesa/<int:mesa_id>/asignar_mozo', methods=['POST'])
def asignar_mozo_mesa(mesa_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    mesa = Table.query.get_or_404(mesa_id)
    comanda = Comanda.query.filter_by(mesa_id=mesa_id, estado='Pendiente').first()
    if not comanda:
        comanda = Comanda(mesa_id=mesa_id, estado='Pendiente', tipo_pedido='Salon')
        mesa.estado = 'Ocupada'
        db.session.add(mesa)
        db.session.add(comanda)
    mozo_id_raw = (request.form.get('mozo_id') or '').strip()
    comanda.mozo_id = int(mozo_id_raw) if mozo_id_raw.isdigit() else None
    db.session.commit()
    return redirect(url_for('mesa_detalle', mesa_id=mesa_id))



with app.app_context():
    try:
        cols_cmd = [r[1] for r in db.session.execute(db.text("PRAGMA table_info(comanda)")).fetchall()]
        if cols_cmd and "propina" not in cols_cmd:
            db.session.execute(db.text("ALTER TABLE comanda ADD COLUMN propina REAL DEFAULT 0"))
            db.session.commit()
    except Exception:
        db.session.rollback()



with app.app_context():
    try:
        cols_c = [r[1] for r in db.session.execute(db.text("PRAGMA table_info(movimiento_caja)")).fetchall()]
        if cols_c and "cerrado" not in cols_c:
            db.session.execute(db.text("ALTER TABLE movimiento_caja ADD COLUMN cerrado BOOLEAN DEFAULT 0"))
            db.session.commit()
    except Exception:
        db.session.rollback()




@app.route('/caja/cerrar', methods=['POST'])
def cerrar_caja_dia():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    if not tiene_rol('Admin', 'Caja'):
        return "Acceso restringido para tu rol.", 403

    from datetime import datetime
    fecha_input = (request.form.get('fecha_cierre') or '').strip()
    fecha_texto = fecha_input if fecha_input else datetime.now().strftime('%d/%m/%Y')

    abiertos = [m for m in MovimientoCaja.query.order_by(MovimientoCaja.id.asc()).all() if not bool(getattr(m, 'cerrado', False))]

    if not abiertos:
        try:
            flash('No hay movimientos abiertos para cerrar en la caja.', 'warning')
        except Exception:
            pass
        return redirect(url_for('gestionar_caja'))

    entradas = sum(float(m.monto or 0.0) for m in abiertos if (m.tipo or '').lower() == 'entrada')
    gastos = sum(float(m.monto or 0.0) for m in abiertos if (m.tipo or '').lower() == 'gasto')
    neto = entradas - gastos

    def suma_medio(medio):
        e = sum(float(m.monto or 0.0) for m in abiertos if (m.tipo or '').lower() == 'entrada' and (m.medio_pago or '').lower() == medio)
        g = sum(float(m.monto or 0.0) for m in abiertos if (m.tipo or '').lower() == 'gasto' and (m.medio_pago or '').lower() == medio)
        return e - g

    
    try:
        from shutil import copy2
        db_file = Path("gastronomico.db")
        if not db_file.exists():
            db_file = Path("instance/gastronomico.db")
        if db_file.exists():
            bkp_dir = Path("backups")
            bkp_dir.mkdir(parents=True, exist_ok=True)
            copy2(db_file, bkp_dir / f"gastronomico_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db")
    except Exception:
        pass

    cierre = CierreCaja(
        fecha_cierre=fecha_texto,
        total_entradas=entradas,
        total_gastos=gastos,
        balance_neto=neto,
        total_efectivo=suma_medio('efectivo'),
        total_tarjeta=suma_medio('tarjeta'),
        total_transferencia=suma_medio('transferencia')
    )
    try:
        db.session.add(cierre)
        db.session.flush()
        cid = cierre.id
        db.session.execute(db.text('CREATE TABLE IF NOT EXISTS cierre_caja_movimiento (cierre_id INTEGER, movimiento_id INTEGER)'))
        for m in abiertos:
            m.cerrado = True
            if hasattr(m, 'cierre_id'):
                try:
                    m.cierre_id = cid
                except Exception:
                    pass
            if m.id is not None:
                db.session.execute(
                    db.text('INSERT INTO cierre_caja_movimiento (cierre_id, movimiento_id) VALUES (:cid, :mid)'),
                    {'cid': cid, 'mid': m.id}
                )
        db.session.commit()
    except Exception:
        try:
            db.session.rollback()
        except Exception:
            pass
    ids_cerrados = [m.id for m in abiertos]
    for mov_id in ids_cerrados:
        db.session.execute(
            db.text("UPDATE movimiento_caja SET cerrado = 1 WHERE id = :id"),
            {"id": mov_id}
        )

    db.session.flush()
    nuevo_cierre_id = cierre.id
    db.session.commit()
    if (request.form.get('abrir_z') or '').strip() == '1':
        return redirect(url_for('ticket_cierre_z', cierre_id=nuevo_cierre_id))
        try:
            db.session.add(cierre)
            db.session.flush()
            cid = cierre.id
            db.session.execute(db.text('CREATE TABLE IF NOT EXISTS cierre_caja_movimiento (cierre_id INTEGER, movimiento_id INTEGER)'))
            for m in abiertos:
                m.cerrado = True
                if hasattr(m, 'cierre_id'):
                    try:
                        m.cierre_id = cid
                    except Exception:
                        pass
                if m.id is not None:
                    db.session.execute(
                        db.text('INSERT INTO cierre_caja_movimiento (cierre_id, movimiento_id) VALUES (:cid, :mid)'),
                        {'cid': cid, 'mid': m.id}
                    )
            db.session.commit()
        except Exception:
            try:
                db.session.rollback()
            except Exception:
                pass
    return redirect(url_for('gestionar_caja'))


@app.route("/bienvenida")
def bienvenida():
    config = ConfiguracionLocal.query.first()
    return render_template("bienvenida.html", config=config)


with app.app_context():
    try:
        cols_cfg = [r[1] for r in db.session.execute(db.text("PRAGMA table_info(configuracion_local)")).fetchall()]
        nuevas_cols = {
            "arca_habilitado": "BOOLEAN DEFAULT 0",
            "arca_entorno": "VARCHAR(20) DEFAULT 'homologacion'",
            "arca_cuit": "VARCHAR(20)",
            "arca_punto_venta": "INTEGER",
            "arca_condicion_iva": "VARCHAR(40)",
            "arca_cert_path": "VARCHAR(255)",
            "arca_key_path": "VARCHAR(255)",
        }
        for col, tipo in nuevas_cols.items():
            if cols_cfg and col not in cols_cfg:
                db.session.execute(db.text(f"ALTER TABLE configuracion_local ADD COLUMN {col} {tipo}"))
        db.session.commit()
    except Exception:
        db.session.rollback()








@app.before_request
def ajustar_cookie_https():
    proto = (request.headers.get('X-Forwarded-Proto') or '').split(',')[0].strip().lower()
    if request.is_secure or proto == 'https':
        app.config['SESSION_COOKIE_SECURE'] = True

def parse_monto_positivo(valor, permitir_cero=False):
    if valor is None:
        return None
    s = str(valor).strip().replace(',', '.')
    if not s:
        return None
    try:
        num = float(s)
    except ValueError:
        return None
    if permitir_cero:
        return num if num >= 0 else None
    return num if num > 0 else None


@app.before_request
def validar_origen_post():
    if request.method == 'POST' and request.endpoint not in ('confirmar_pedido_carta',):
        origin = (request.headers.get('Origin') or '').strip()
        referer = (request.headers.get('Referer') or '').strip()
        host_url = request.host_url.rstrip('/')
        if origin and not origin.startswith(host_url):
            return "Origen de petición no permitido.", 403
        if not origin and referer and not referer.startswith(host_url):
            return "Origen de petición no permitido.", 403



def obtener_ruta_db():
    for candidata in (Path("gastronomico.db"), Path("instance/gastronomico.db")):
        if candidata.exists():
            return candidata
    return Path("gastronomico.db")


def crear_backup_seguro():
    db_path = obtener_ruta_db()
    if not db_path.exists():
        return None
    bkp_dir = Path("backups")
    bkp_dir.mkdir(parents=True, exist_ok=True)
    nombre_archivo = f"gastronomico_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
    destino = bkp_dir / nombre_archivo
    origen_conn = sqlite3.connect(str(db_path))
    destino_conn = sqlite3.connect(str(destino))
    try:
        origen_conn.backup(destino_conn)
    finally:
        destino_conn.close()
        origen_conn.close()
    return destino

def tiene_rol(*roles_permitidos):
    if 'user_id' not in session:
        return False
    rol_actual = (session.get('user_rol') or '').strip().lower()
    if rol_actual == 'admin':
        return True
    permitidos = {r.strip().lower() for r in roles_permitidos}
    return rol_actual in permitidos

def emitir_comprobante_arca(config, importe_total, comanda_id=None, tipo_comprobante='Factura B', forzar_prueba=False):
    if not config or not getattr(config, 'arca_habilitado', False):
        return {'ok': False, 'omitido': True, 'error': 'El módulo ARCA no está habilitado.'}

    entorno = (getattr(config, 'arca_entorno', None) or 'homologacion').strip().lower()
    pv = int(getattr(config, 'arca_punto_venta', None) or 1)
    ultimo = (
        ComprobanteArca.query
        .filter_by(punto_venta=pv, tipo_comprobante=tipo_comprobante)
        .order_by(ComprobanteArca.numero_comprobante.desc())
        .first()
    )
    nro_comp = (ultimo.numero_comprobante + 1) if ultimo else 1

    cert_path = (getattr(config, 'arca_cert_path', None) or '').strip()
    key_path = (getattr(config, 'arca_key_path', None) or '').strip()
    tiene_archivos = bool(cert_path and key_path and Path(cert_path).exists() and Path(key_path).exists())

    es_simulacion = forzar_prueba or (not tiene_archivos)
    cae_simulado = f"74{datetime.now().strftime('%y%m%d%H%M%S')}"[:14]
    vto_cae = datetime.now().strftime('%Y-%m-%d')

    comp = ComprobanteArca(
        comanda_id=comanda_id,
        tipo_comprobante=tipo_comprobante,
        punto_venta=pv,
        numero_comprobante=nro_comp,
        cae=cae_simulado if es_simulacion else None,
        vencimiento_cae=vto_cae if es_simulacion else None,
        importe_total=float(importe_total or 0.0),
        entorno=entorno,
        modo_simulacion=es_simulacion,
        estado='Simulado (Prueba)' if es_simulacion else 'Pendiente WS'
    )
    db.session.add(comp)
    db.session.commit()

    return {
        'ok': True,
        'omitido': False,
        'comprobante_id': comp.id,
        'punto_venta': pv,
        'numero_comprobante': nro_comp,
        'cae': comp.cae,
        'vencimiento_cae': comp.vencimiento_cae,
        'entorno': entorno,
        'modo_simulacion': es_simulacion,
        'estado': comp.estado
    }


@app.route('/arca/probar-comprobante', methods=['POST'])
def probar_comprobante_arca():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    config = ConfiguracionLocal.query.first()
    monto_raw = (request.form.get('monto_prueba') or '1500').replace(',', '.').strip()
    try:
        monto_val = max(0.0, float(monto_raw))
    except ValueError:
        monto_val = 1500.0

    res = emitir_comprobante_arca(config, importe_total=monto_val, tipo_comprobante='Factura B', forzar_prueba=True)
    if not res.get('ok'):
        return redirect(url_for('index'))

    return redirect(url_for('index'))



@app.route('/cambiar-password', methods=['GET', 'POST'])
def cambiar_password():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    usuario = User.query.get(session['user_id'])
    if not usuario:
        session.clear()
        return redirect(url_for('login'))

    mensaje = None
    error = None

    if request.method == 'POST':
        actual = request.form.get('password_actual') or ''
        nueva = request.form.get('password_nueva') or ''
        confirmar = request.form.get('password_confirmar') or ''

        if not usuario.check_password(actual):
            error = "La contraseña actual no es correcta."
        elif len(nueva) < 6:
            error = "La nueva contraseña debe tener al menos 6 caracteres."
        elif nueva != confirmar:
            error = "La confirmación no coincide con la nueva contraseña."
        else:
            usuario.set_password(nueva)
            db.session.commit()
            mensaje = "Contraseña actualizada correctamente."

    html = f"""
    <!doctype html>
    <html lang="es">
    <head>
      <meta charset="utf-8">
      <meta name="viewport" content="width=device-width, initial-scale=1">
      <title>Cambiar Contraseña</title>
      <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css" rel="stylesheet">
    </head>
    <body class="bg-light d-flex align-items-center min-vh-100">
      <div class="container" style="max-width: 420px;">
        <div class="card shadow-sm border-0">
          <div class="card-body p-4">
            <h5 class="mb-3">Cambiar contraseña</h5>
            {f'<div class="alert alert-success py-2 small">{mensaje}</div>' if mensaje else ''}
            {f'<div class="alert alert-danger py-2 small">{error}</div>' if error else ''}
            <form method="post">
              <div class="mb-2">
                <label class="form-label small">Contraseña actual</label>
                <input type="password" name="password_actual" class="form-control form-control-sm" required>
              </div>
              <div class="mb-2">
                <label class="form-label small">Nueva contraseña (mín. 6 caracteres)</label>
                <input type="password" name="password_nueva" class="form-control form-control-sm" minlength="6" required>
              </div>
              <div class="mb-3">
                <label class="form-label small">Confirmar nueva contraseña</label>
                <input type="password" name="password_confirmar" class="form-control form-control-sm" minlength="6" required>
              </div>
              <div class="d-flex justify-content-between align-items-center">
                <a href="/" class="btn btn-sm btn-outline-secondary">Volver</a>
                <button type="submit" class="btn btn-sm btn-primary">Guardar contraseña</button>
              </div>
            </form>
          </div>
        </div>
      </div>
    </body>
    </html>
    """
    return html



@app.route('/seguridad/backup', methods=['POST'])
def generar_backup_manual():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    if not tiene_rol('Admin'):
        return "Acceso restringido a Administrador.", 403

    archivo = crear_backup_seguro()
    if not archivo or not archivo.exists():
        return "No se encontró la base de datos para respaldar.", 404

    return send_file(
        str(archivo.resolve()),
        as_attachment=True,
        download_name=archivo.name
    )


@app.route('/seguridad/backups', methods=['GET'])
def listar_backups():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    if not tiene_rol('Admin'):
        return "Acceso restringido a Administrador.", 403

    bkp_dir = Path("backups")
    archivos = []
    if bkp_dir.exists():
        for f in sorted(bkp_dir.glob("*.db"), key=lambda x: x.stat().st_mtime, reverse=True)[:15]:
            archivos.append({
                "nombre": f.name,
                "tamano_kb": round(f.stat().st_size / 1024, 1)
            })
    return jsonify({"ok": True, "backups": archivos})



def _escapar_pdf_texto(texto):
    s = str(texto or "")
    s = s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return s.encode("latin-1", errors="replace").decode("latin-1")


def _abreviar_medio(medio):
    m = (medio or "").strip().lower()
    if m == "efectivo":
        return "EFECTIVO"
    if m == "tarjeta":
        return "TARJETA"
    if m == "transferencia":
        return "TRANSF."
    return m[:8].upper() if m else "-"


def _modo_arca_texto(config):
    for attr in ('usa_arca', 'arca_habilitado', 'facturacion_arca', 'modo_arca', 'cuit'):
        val = getattr(config, attr, None) if config is not None else None
        if isinstance(val, bool) and val:
            return 'CON ARCA (Fiscal)'
        if isinstance(val, str) and val.strip() and val.strip().lower() not in ('0', 'false', 'no', 'sin_arca', 'none'):
            if attr == 'modo_arca' and 'sin' in val.strip().lower():
                return 'SIN ARCA (Control Interno)'
            return 'CON ARCA (Fiscal)'
    return 'SIN ARCA (Control Interno)'


def _obtener_movimientos_de_cierre(cierre_id):
    ids_vinculados = []
    try:
        rows = db.session.execute(
            db.text('SELECT movimiento_id FROM cierre_caja_movimiento WHERE cierre_id = :cid ORDER BY movimiento_id ASC'),
            {'cid': cierre_id}
        ).fetchall()
        ids_vinculados = [r[0] for r in rows if r and r[0] is not None]
    except Exception:
        ids_vinculados = []
    if ids_vinculados:
        return MovimientoCaja.query.filter(MovimientoCaja.id.in_(ids_vinculados)).order_by(MovimientoCaja.id.asc()).all()
    try:
        if hasattr(MovimientoCaja, 'cierre_id'):
            return MovimientoCaja.query.filter_by(cierre_id=cierre_id).order_by(MovimientoCaja.id.asc()).all()
    except Exception:
        pass
    return []


def generar_pdf_cierre_z_bytes(cierre, config, movimientos_cierre):
    nl = chr(10)
    negocio = getattr(config, 'nombre_comercio', None) or 'RestoFlow'
    modo_arca = _modo_arca_texto(config)
    lineas = [
        f'COMPROBANTE DE CIERRE Z - {negocio}',
        f'Cierre Nro: #{cierre.id} | Fecha: {cierre.fecha_cierre} | {modo_arca}',
        '--------------------------------------------------------------------',
        f'Total Entradas:        $ {float(cierre.total_entradas or 0):10.2f}',
        f'Total Gastos:          $ {float(cierre.total_gastos or 0):10.2f}',
        f'Balance Neto:          $ {float(cierre.balance_neto or 0):10.2f}',
        '--------------------------------------------------------------------',
        f'Efectivo Neto:         $ {float(cierre.total_efectivo or 0):10.2f}',
        f'Tarjeta Neto:          $ {float(cierre.total_tarjeta or 0):10.2f}',
        f'Transferencia Neto:    $ {float(cierre.total_transferencia or 0):10.2f}',
        '--------------------------------------------------------------------',
        'DETALLE DE MOVIMIENTOS DEL CIERRE:',
    ]
    if not movimientos_cierre:
        lineas.append('  (Sin movimientos detallados registrados en este cierre)')
    else:
        for m in movimientos_cierre[:38]:
            signo = '+' if (m.tipo or '').lower() == 'entrada' else '-'
            medio = _abreviar_medio(m.medio_pago)
            monto = float(m.monto or 0)
            concepto = (m.concepto or '').strip()[:28]
            lineas.append(f' {signo}${monto:8.2f} | {medio:8s} | {concepto}')
    stream_cmds = ['BT', '/F1 9.5 Tf', '36 762 Td', '13.5 TL']
    for idx, ln in enumerate(lineas):
        texto_esc = _escapar_pdf_texto(ln)
        stream_cmds.append(f'/F1 11.5 Tf ({texto_esc}) Tj /F1 9.5 Tf T*' if idx == 0 else f'({texto_esc}) Tj T*')
    stream_cmds.append('ET')
    content_stream = nl.join(stream_cmds).encode('latin-1', errors='replace')
    objs = [
        ('1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj' + nl).encode('latin-1'),
        ('2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj' + nl).encode('latin-1'),
        ('3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj' + nl).encode('latin-1'),
        (f'4 0 obj << /Length {len(content_stream)} >> stream' + nl).encode('latin-1') + content_stream + (nl + 'endstream endobj' + nl).encode('latin-1'),
        ('5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj' + nl).encode('latin-1'),
    ]
    pdf = bytearray(('%PDF-1.4' + nl).encode('latin-1'))
    offsets = [0]
    for obj in objs:
        offsets.append(len(pdf))
        pdf.extend(obj)
    xref_pos = len(pdf)
    pdf.extend(('xref' + nl + f'0 {len(offsets)}' + nl).encode('latin-1'))
    pdf.extend(('0000000000 65535 f ' + nl).encode('latin-1'))
    for off in offsets[1:]:
        pdf.extend((f'{off:010d} 00000 n ' + nl).encode('latin-1'))
    pdf.extend((f'trailer << /Size {len(offsets)} /Root 1 0 R >>' + nl + 'startxref' + nl + f'{xref_pos}' + nl + '%%EOF' + nl).encode('latin-1'))
    return bytes(pdf)


@app.route('/caja/cierre/<int:cierre_id>/pdf')
def descargar_cierre_z_pdf(cierre_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    if not tiene_rol('Admin', 'Caja'):
        return "Acceso restringido para tu rol.", 403

    cierre = CierreCaja.query.get_or_404(cierre_id)
    config = ConfiguracionLocal.query.first()
    movs = _obtener_movimientos_de_cierre(cierre.id)
    pdf_bytes = generar_pdf_cierre_z_bytes(cierre, config, movs)
    nombre_pdf = f"cierre_z_{cierre.id}.pdf"
    return send_file(
        io.BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=nombre_pdf
    )


@app.route('/caja/cierre/<int:cierre_id>/ticket')
def ticket_cierre_z(cierre_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    if not tiene_rol('Admin', 'Caja'):
        return "Acceso restringido para tu rol.", 403

    cierre = CierreCaja.query.get_or_404(cierre_id)
    config = ConfiguracionLocal.query.first()
    negocio = getattr(config, 'nombre_comercio', None) or 'RestoFlow'
    modo_arca = _modo_arca_texto(config)
    movs = _obtener_movimientos_de_cierre(cierre.id)

    filas_mov = ""
    for m in movs[:50]:
        es_entrada = (m.tipo or '').lower() == 'entrada'
        signo = "+" if es_entrada else "-"
        color_m = "#15803d" if es_entrada else "#b91c1c"
        monto_fmt = f"{signo}"
        filas_mov += (
            f"<tr><td>{m.concepto or ''}</td><td>{m.medio_pago or ''}</td>"
            f"<td style='text-align:right;color:{color_m};font-weight:600;'>{monto_fmt}</td></tr>"
        )

    if not filas_mov:
        filas_mov = "<tr><td colspan='3' style='text-align:center;color:#64748b;'>Sin movimientos detallados en este cierre</td></tr>"

    return f"""
    <!doctype html>
    <html lang="es">
    <head>
      <meta charset="utf-8">
      <title>Cierre Z #{cierre.id}</title>
      <style>
        body {{ font-family: Arial, sans-serif; background: #f1f5f9; margin: 0; padding: 20px; color: #0f172a; }}
        .ticket {{ max-width: 440px; margin: 0 auto; background: #fff; padding: 20px; border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,.08); }}
        h2 {{ margin: 0 0 4px 0; font-size: 18px; text-align: center; }}
        .sub {{ text-align: center; font-size: 12px; color: #475569; margin-bottom: 14px; }}
        .linea {{ border-top: 1px dashed #94a3b8; margin: 12px 0; }}
        .fila {{ display: flex; justify-content: space-between; font-size: 13px; margin: 5px 0; }}
        .total {{ font-size: 15px; font-weight: 700; }}
        table {{ width: 100%; border-collapse: collapse; font-size: 12px; margin-top: 8px; }}
        th, td {{ padding: 4px 2px; border-bottom: 1px solid #e2e8f0; text-align: left; }}
        .acciones {{ display: flex; gap: 8px; margin-top: 16px; justify-content: center; flex-wrap: wrap; }}
        .btn {{ padding: 8px 12px; border-radius: 6px; text-decoration: none; font-size: 13px; border: none; cursor: pointer; font-weight: 600; }}
        .btn-print {{ background: #0f172a; color: #fff; }}
        .btn-pdf {{ background: #16a34a; color: #fff; }}
        .btn-back {{ background: #e2e8f0; color: #0f172a; }}
        @media print {{ body {{ background: #fff; padding: 0; }} .ticket {{ box-shadow: none; max-width: 100%; }} .acciones {{ display: none; }} }}
      </style>
    </head>
    <body>
      <div class="ticket">
        <h2>COMPROBANTE CIERRE Z</h2>
        <div class="sub">{negocio} &bull; Cierre #{cierre.id} &bull; {cierre.fecha_cierre}<br><strong>{modo_arca}</strong></div>
        <div class="linea"></div>
        <div class="fila"><span>Total Entradas:</span><strong></strong></div>
        <div class="fila"><span>Total Gastos:</span><strong></strong></div>
        <div class="fila total"><span>Balance Neto:</span><span></span></div>
        <div class="linea"></div>
        <div class="fila"><span>Efectivo Neto:</span><span></span></div>
        <div class="fila"><span>Tarjeta Neto:</span><span></span></div>
        <div class="fila"><span>Transferencia Neto:</span><span></span></div>
        <div class="linea"></div>
        <div style="font-size:12px;font-weight:700;">Detalle de movimientos del cierre</div>
        <table>
          <thead><tr><th>Concepto</th><th>Medio</th><th style="text-align:right;">Monto</th></tr></thead>
          <tbody>{filas_mov}</tbody>
        </table>
        <div class="acciones">
          <button class="btn btn-print" onclick="window.print()">Imprimir ticket</button>
          <a class="btn btn-pdf" href="/caja/cierre/{cierre.id}/pdf">Descargar PDF</a>
          <a class="btn btn-back" href="/caja">Volver a Caja</a>
        </div>
      </div>
    </body>
    </html>
    """


if __name__ == '__main__':
    debug_env = (os.environ.get('FLASK_DEBUG') or '').strip().lower()
    env_mode = (os.environ.get('FLASK_ENV') or os.environ.get('APP_ENV') or '').strip().lower()
    if debug_env in ('1', 'true', 'yes'):
        usar_debug = True
    elif debug_env in ('0', 'false', 'no') or env_mode == 'production':
        usar_debug = False
    else:
        usar_debug = True
    app.run(debug=usar_debug)
    

with app.app_context():
    db.create_all()
    if not User.query.filter_by(username="admin").first(): u = User(username="admin", rol="Admin"); u.set_password("123456"); db.session.add(u); db.session.commit()
