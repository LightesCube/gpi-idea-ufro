# Configuración versionada de OpenProject para GPI (componente C-04).
# Se ejecuta dentro del contenedor web con:  ./gpi configurar
# Es idempotente: puede ejecutarse las veces que se quiera. Cada paso informa GPI_OK o GPI_FALLO
# y un fallo no detiene los demás (GPI funciona en modo básico aunque falten tipos o atributos).

TIPOS = ['Informe de avance', 'Informe final', 'Boleta de garantía', 'Postulación', 'Notificación de resultados',
         'Inicio de ejecución', 'Término de ejecución', 'Actividad del proyecto'].freeze
ATRIBUTOS = [
  ['Fuente de financiamiento', 'list', %w[ANID CORFO Interno Otra]],
  ['Estado del proyecto', 'list', ['En preparación', 'Postulado', 'Adjudicado', 'Firma de convenio y resolución', 'En proceso',
                                   'Cierre', 'Terminado', 'No adjudicado', 'No postulado', 'No ejecutado']],
  ['Investigador responsable', 'string', nil],
  ['Ejecutor', 'string', nil],
  ['Fecha de inicio', 'date', nil],
  ['Fecha de término', 'date', nil],
  ['Presupuesto adjudicado', 'int', nil],
  ['Saldo disponible', 'int', nil],
  ['Año', 'string', nil]
].freeze

def paso(nombre)
  yield
  puts "GPI_OK #{nombre}"
rescue StandardError, ScriptError => e
  puts "GPI_FALLO #{nombre}: #{e.class}: #{e.message.to_s.tr("\n", ' ')[0, 300]}"
end

admin = User.find_by(login: 'admin') || User.where(admin: true).order(:id).first
puts "GPI_INFO OpenProject #{OpenProject::VERSION} · administrador: #{admin&.login}"

paso('regla de claves (3 de 4 tipos, 10 caracteres)') do
  # Regla de claves: GPI exige 10 caracteres o más y minúscula, mayúscula y número;
  # el símbolo es opcional. OpenProject pedía además un símbolo; se ajusta para admitir claves como las que definió el autor.
  begin
    Setting.password_min_length = 10 if Setting.password_min_length.to_i < 10
    Setting.password_active_rules = %w[lowercase uppercase numeric]
    Setting.password_min_adhered_rules = 3 if Setting.respond_to?(:password_min_adhered_rules=)
    puts "GPI_INFO regla de claves: mínimo #{Setting.password_min_length} caracteres; tipos #{Setting.password_active_rules.join(', ')}"
  rescue StandardError => e
    puts "GPI_INFO no se pudo ajustar la regla de claves: #{e.message}"
  end
end

paso('clave del administrador') do
  clave = ENV['GPI_ADMIN_PASSWORD'].to_s
  raise 'falta GPI_ADMIN_PASSWORD' if clave.empty?
  admin.password = clave
  admin.password_confirmation = clave
  admin.force_password_change = false
  admin.language = 'es'
  # Desbloquea la cuenta si quedó bloqueada por intentos fallidos
  admin.failed_login_count = 0 if admin.respond_to?(:failed_login_count=)
  admin.last_failed_login_on = nil if admin.respond_to?(:last_failed_login_on=)
  admin.status = User.statuses[:active] if admin.respond_to?(:status=) && defined?(User.statuses) && User.statuses[:active]
  admin.save!
end

paso('título de la aplicación') do
  Setting.app_title = 'Gestor de Proyectos iDEA UFRO'
end

# OpenProject cambia entre versiones el modelo de tipos. En 17.9.7 los flujos de estado cuelgan de
# «variantes de tipo» (workflows.type_variant_id) y Project#types ya no existe. Todo se busca por reflexión
# y se informa con líneas GPI_INFO para poder diagnosticar otra versión.
def clase_de(asoc)
  asoc.klass
rescue StandardError
  nil
end

def asociaciones(modelo)
  modelo.reflect_on_all_associations.map { |a| [a, clase_de(a)] }
end

def describir(modelo)
  asociaciones(modelo).select { |_, k| k && k.name =~ /Type|Variant/ }
                      .map { |a, k| "#{a.name}(#{a.macro}→#{k.name})" }.join(', ')
end

VARIANTE = (defined?(TypeVariant) ? TypeVariant : nil) ||
           ObjectSpace.each_object(Class).find { |c| c < ActiveRecord::Base && c.name =~ /\A(?:Types?::)?(?:Type)?Variant\z/ rescue false }

def variantes_de(tipo)
  return [] unless VARIANTE
  col = VARIANTE.column_names.find { |c| c == 'type_id' }
  col ? VARIANTE.where(col => tipo.id).to_a : []
end

paso('diagnóstico del modelo de tipos') do
  puts "GPI_INFO asociaciones de Type: #{describir(Type)}"
  puts "GPI_INFO asociaciones de Project: #{describir(Project)}"
  puts "GPI_INFO modelo de variantes: #{VARIANTE ? "#{VARIANTE.name} (#{VARIANTE.column_names.join(', ')})" : 'no encontrado'}"
  conn = ActiveRecord::Base.connection
  conn.tables.grep(/type|variant/).sort.each do |t|
    puts "GPI_INFO tabla #{t}: #{conn.columns(t).map(&:name).join(', ')}"
  end
end

paso('corregir exclusión de backlog') do
  # La versión anterior de este guion agregó por error los tipos de hito a «backlog_excluded_types».
  tipos = Type.where(name: TIPOS).to_a
  if Project.reflect_on_association(:backlog_excluded_types)
    Project.find_each { |pr| pr.backlog_excluded_types.delete(*(pr.backlog_excluded_types.to_a & tipos)) }
  end
end

paso('tipos de hito') do
  base = Type.where(is_milestone: true).order(:position).first
  TIPOS.each do |nombre|
    tipo = Type.find_or_initialize_by(name: nombre)
    tipo.is_milestone = true
    tipo.is_default = true if tipo.respond_to?(:is_default=)
    tipo.is_in_roadmap = true if tipo.respond_to?(:is_in_roadmap=)
    tipo.color_id ||= base&.color_id if tipo.respond_to?(:color_id)
    tipo.position ||= (Type.maximum(:position) || 0) + 1
    tipo.save!
    next unless base
    if Workflow.column_names.include?('type_id')
      next if Workflow.where(type_id: tipo.id).exists?
      Workflow.where(type_id: base.id).find_each { |w| Workflow.create!(w.attributes.except('id').merge('type_id' => tipo.id)) }
    elsif Workflow.column_names.include?('type_variant_id') && VARIANTE
      origen = variantes_de(base)
      destino = variantes_de(tipo)
      if destino.empty? && origen.any?
        # crea una variante para el tipo copiando la del tipo base
        atrs = origen.first.attributes.except('id', 'created_at', 'updated_at').merge('type_id' => tipo.id)
        destino = [VARIANTE.create!(atrs)]
      end
      # La variante es global (sin proyecto dueño), es la predeterminada del tipo y se activa en proyectos nuevos.
      # Corrige además la versión anterior de este guion, que la dejó asociada a un proyecto.
      destino.each do |v|
        v.project_id = nil if v.respond_to?(:project_id=)
        v.is_default_variant = true if v.respond_to?(:is_default_variant=)
        v.enabled_in_new_projects = true if v.respond_to?(:enabled_in_new_projects=)
        v.save!(validate: false)
      end
      puts "GPI_INFO #{nombre}: variantes base #{origen.map(&:id)} → propias #{destino.map(&:id)}"
      next if destino.empty? || Workflow.where(type_variant_id: destino.map(&:id)).exists?
      Workflow.where(type_variant_id: origen.first.id).find_each do |w|
        Workflow.create!(w.attributes.except('id').merge('type_variant_id' => destino.first.id))
      end
    end
  end
end

paso('habilitar los tipos de hito en los proyectos') do
  tipos = Type.where(name: TIPOS).to_a
  raise 'los tipos de hito no existen' if tipos.empty?
  if defined?(ProjectType) && ProjectType.column_names.include?('type_id')
    # OpenProject 17.9: cada tipo se habilita en un proyecto con una fila de project_types (proyecto, tipo, variante)
    con_variante = ProjectType.column_names.include?('variant_id')
    nuevos = 0
    Project.find_each do |pr|
      tipos.each do |t|
        pt = ProjectType.find_or_initialize_by(project_id: pr.id, type_id: t.id)
        pt.variant_id ||= variantes_de(t).find { |v| v.project_id.nil? }&.id || variantes_de(t).first&.id if con_variante
        next unless pt.new_record? || pt.changed?
        pt.save!
        nuevos += 1
      end
    end
    puts "GPI_INFO tipos habilitados mediante project_types: #{nuevos} fila(s) nuevas o corregidas"
  elsif Project.method_defined?(:types)
    Project.find_each do |pr|
      faltan = tipos - pr.types.to_a
      pr.types << faltan if faltan.any?
    end
  else
    raise "no se reconoce cómo habilitar tipos por proyecto (#{describir(Project)})"
  end
end
paso('atributos de proyecto') do
  seccion = nil
  if defined?(ProjectCustomFieldSection)
    seccion = ProjectCustomFieldSection.find_by(name: 'GPI') || ProjectCustomFieldSection.create!(name: 'GPI')
  end
  ATRIBUTOS.each do |nombre, formato, opciones|
    campo = ProjectCustomField.find_by(name: nombre)
    unless campo
      campo = ProjectCustomField.new(name: nombre, field_format: formato, is_required: false)
      campo.custom_field_section_id = seccion.id if seccion && campo.respond_to?(:custom_field_section_id=)
      campo.possible_values = opciones if opciones
      campo.save!
    end
    # Lista existente: se agregan las opciones nuevas sin tocar las que ya tienen valores asignados
    if opciones && campo.respond_to?(:custom_options)
      actuales = campo.custom_options.map(&:value)
      faltan = opciones - actuales
      unless faltan.empty?
        pos = campo.custom_options.maximum(:position) || 0
        faltan.each_with_index { |v, i| campo.custom_options.create!(value: v, position: pos + i + 1) }
      end
    end
    # Activo en todos los proyectos, también en los que se creen después a mano en OpenProject
    if campo.respond_to?(:is_for_all=) && !campo.is_for_all
      campo.is_for_all = true
      campo.save!(validate: false)
    end
    next unless defined?(ProjectCustomFieldProjectMapping)
    Project.where("identifier NOT LIKE 'fuente-%'").find_each do |pr|
      ProjectCustomFieldProjectMapping.find_or_create_by!(project_id: pr.id, custom_field_id: campo.id)
    end
  end
end

paso('correos de OpenProject: remitente y explicación') do
  # El remitente (mail_from) se fija por variable de entorno en infra/docker-compose.gpi.yml
  sitio = ENV['GPI_SITIO_URL'].to_s.strip
  contacto = ENV['GPI_COORDINACION'].to_s.split(',').map(&:strip).reject { |c| c.empty? || c.end_with?('.local') }.first
  encabezado = 'Este correo lo envía el Gestor de Proyectos del Instituto iDEA de la Universidad de La Frontera (GPI), ' \
               'el sistema con que el instituto sigue sus proyectos y los plazos de informes y garantías.'
  pie = ['¿Por qué recibe este correo? Usted participa en un proyecto del Instituto iDEA UFRO. Si el correo trae un enlace ' \
         'para activar su cuenta, sirve para que elija su contraseña y vea los proyectos y plazos que le corresponden. ' \
         'El sistema nunca le pedirá datos bancarios ni personales.']
  pie << "Dirección del sistema: #{sitio}" unless sitio.empty?
  if sitio =~ %r{\Ahttps://\d+\.\d+\.\d+\.\d+}
    pie << 'La primera vez, el navegador puede advertir que la conexión no es privada: el sitio usa un certificado propio. ' \
           'Elija «Mostrar detalles» o «Avanzado» y luego «Visitar el sitio».'
  end
  pie << "Consultas: #{contacto}" if contacto
  [[:emails_header, encabezado], [:emails_footer, pie.join("\n\n")]].each do |clave, texto|
    actual = Setting.send(clave)
    Setting.send("#{clave}=", actual.is_a?(Hash) ? actual.merge('es' => texto, 'en' => texto) : texto)
  end
end

paso('archivar proyectos de demostración') do
  Project.where(identifier: %w[demo-project your-scrum-project]).find_each { |pr| pr.update_columns(active: false) }
end

paso('avisos por fecha nativos (7 días antes y vencidos cada 3 días)') do
  NotificationSetting.where(project_id: nil).update_all(due_date: 7, overdue: 3)
end

if ENV['GPI_GENERAR_TOKEN'] == '1'
  paso('token de la API') do
    token = nil
    ultimo = nil
    [-> { Token::API.create!(user: admin, token_name: 'GPI') },
     -> { Token::API.create!(user: admin, data: { 'name' => 'GPI' }) },
     -> { Token::API.create!(user: admin) }].each do |intento|
      begin
        token = intento.call
        break
      rescue StandardError => e
        ultimo = e
      end
    end
    raise ultimo unless token
    puts "GPI_TOKEN=#{token.plain_value}"
  end
end
