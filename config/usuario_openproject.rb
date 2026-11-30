# Crea o actualiza un usuario de OpenProject con la misma clave que tendrá en el panel de GPI.
# Lo ejecuta ./gpi usuario; la clave llega por variable de entorno y no se imprime.
login  = ENV.fetch('GPI_U_LOGIN').strip
clave  = ENV.fetch('GPI_U_CLAVE')
nombre = ENV.fetch('GPI_U_NOMBRE', '').strip
correo = ENV.fetch('GPI_U_CORREO', '').strip
admin  = ENV.fetch('GPI_U_ADMIN', '1') == '1'

partes = nombre.split(/\s+/, 2)
nombres = partes[0].to_s.empty? ? login.capitalize : partes[0]
apellido = partes[1].to_s.empty? ? 'GPI' : partes[1..].join(' ')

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

user = User.where('LOWER(login) = ?', login.downcase).first
nuevo = user.nil?
user ||= User.new(login: login)
user.firstname = nombres if nuevo || !nombre.empty?
user.lastname = apellido if nuevo || !nombre.empty?
user.mail = correo unless correo.empty?
user.mail = "#{login.downcase}@gpi.local" if user.mail.to_s.empty?
user.admin = admin if nuevo || login.downcase != 'admin'
user.admin = true if login.downcase == 'admin'
user.language = 'es'
user.password = clave
user.password_confirmation = clave
user.force_password_change = false
user.failed_login_count = 0 if user.respond_to?(:failed_login_count=)
user.last_failed_login_on = nil if user.respond_to?(:last_failed_login_on=)
user.status = User.statuses[:active] if user.respond_to?(:status=) && defined?(User.statuses) && User.statuses[:active]
if user.save
  puts "GPI_OK usuario #{user.login} #{nuevo ? 'creado' : 'actualizado'} en OpenProject#{user.admin? ? ' (administrador)' : ''}"
else
  puts "GPI_FALLO usuario #{login}: #{user.errors.full_messages.join('; ')}"
end
