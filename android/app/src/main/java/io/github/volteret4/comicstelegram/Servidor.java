package io.github.volteret4.comicstelegram;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.Environment;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.util.Log;

import com.chaquo.python.PyException;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.File;
import java.io.FileOutputStream;
import java.nio.file.Files;
import java.nio.charset.StandardCharsets;

/**
 * La web (Flask, envio/app.py) corriendo en su propio proceso («:web», ver el manifiesto), como servicio en primer
 * plano para que Android no la cierre: así el vigilante sigue leyendo Telegram con la app cerrada.
 *
 * Reiniciar la web (al guardar la configuración) es terminar este proceso: Principal lo ve caído y lo vuelve a
 * arrancar, igual que Android con START_STICKY. Pararla (Ajustes de la web o el botón del aviso) es parar() o
 * PARAR: avisa a Principal para que no la vuelva a arrancar y termina el proceso.
 */
public class Servidor extends Service {
	static final String TAG = "ComicsTelegram";
	static final String PARAR = "io.github.volteret4.comicstelegram.PARAR";
	static final String PARADA = "io.github.volteret4.comicstelegram.PARADA";   // a Principal: cierra la ventana
	static final String SINCRONIZAR = "io.github.volteret4.comicstelegram.SINCRONIZAR";   // la alarma, a Arranque
	static final int PUERTO = 8796;
	private static final String CANAL = "web";
	private static Servidor yo;
	private static boolean pythonEnMarcha;
	private PowerManager.WakeLock cerrojo;

	/** Carpeta de datos por defecto (la de config.py con HOME = carpeta privada de la app). */
	static File datos(Context c) {
		return new File(c.getFilesDir(), ".local/state/comics_envio");
	}

	/** Aquí deja Python el motivo si la web no arranca (lo enseña Principal). */
	static File fallo(Context c) {
		return new File(c.getFilesDir(), "fallo_web.txt");
	}

	static void arrancar(Context c) {
		Intent i = new Intent(c, Servidor.class);
		if (Build.VERSION.SDK_INT >= 26) c.startForegroundService(i);
		else c.startService(i);
	}

	/**
	 * La alarma de «Sincronizar cada X horas»: a los minutos de sincronizar_android (lo escribe envio/arranque.py),
	 * o ninguna si no está. Inexacta (Android la junta con otras para gastar menos batería).
	 */
	static void programar(Context c) {
		AlarmManager am = c.getSystemService(AlarmManager.class);
		PendingIntent pi = PendingIntent.getBroadcast(c, 2, new Intent(c, Arranque.class).setAction(SINCRONIZAR),
				PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
		long minutos = 0;
		try {
			File f = new File(datos(c), "sincronizar_android");
			if (f.exists()) minutos = Long.parseLong(new String(Files.readAllBytes(f.toPath()), StandardCharsets.UTF_8).trim());
		} catch (Exception e) {
			Log.w(TAG, "sincronizar_android", e);
		}
		am.cancel(pi);
		if (minutos > 0) am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, System.currentTimeMillis() + minutos * 60_000L, pi);
	}

	/** Arranca la web para sincronizar (Python lo ve en la marca «sincronizar_ahora» y se para sola al acabar). */
	static void sincronizar(Context c) {
		try (FileOutputStream f = new FileOutputStream(new File(datos(c), "sincronizar_ahora"))) {
			f.write('1');
		} catch (Exception e) {
			Log.w(TAG, "sincronizar_ahora", e);
		}
		try {
			arrancar(c);
		} catch (RuntimeException e) {
			// Android 12+ no deja arrancar un servicio en primer plano desde segundo plano si la app tiene
			// restricciones de batería: Principal las pide quitar
			Log.w(TAG, "No se puede arrancar para sincronizar", e);
		}
	}

	/** Desde Python (app.py, parar()): la web se para hasta que se vuelva a abrir la app. */
	public static void parar() {
		Servidor s = yo;
		if (s != null) new Handler(Looper.getMainLooper()).post(s::terminar);
	}

	@Override
	public void onCreate() {
		super.onCreate();
		yo = this;
		primerPlano();
		programar(this);       // abrirla a mano también cuenta: la próxima sincronización, a X horas de ahora
		PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
		cerrojo = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "ComicsTelegram:web");
		cerrojo.setReferenceCounted(false);
	}

	@Override
	public int onStartCommand(Intent intent, int flags, int startId) {
		if (intent != null && PARAR.equals(intent.getAction())) {
			terminar();
			return START_NOT_STICKY;
		}
		primerPlano();
		if (!pythonEnMarcha) {
			pythonEnMarcha = true;
			Thread t = new Thread(this::correr, "python");
			t.setDaemon(true);
			t.start();
		}
		return START_STICKY;
	}

	private void correr() {
		fallo(this).delete();
		try {
			if (!Python.isStarted()) Python.start(new AndroidPlatform(this));
			Python.getInstance().getModule("android_main").callAttr("arrancar",
					getFilesDir().getAbsolutePath(),
					Environment.getExternalStorageDirectory().getAbsolutePath(),
					getApplicationInfo().nativeLibraryDir,
					getCacheDir().getAbsolutePath(),
					getPackageCodePath());
			Log.w(TAG, "La web ha terminado");
		} catch (PyException e) {
			Log.e(TAG, "La web no arranca", e);
			try (FileOutputStream f = new FileOutputStream(fallo(this))) {
				f.write(String.valueOf(e.getMessage()).getBytes(StandardCharsets.UTF_8));
			} catch (Exception ignorada) {
				// sin el archivo, Principal solo dice que no arranca
			}
		}
		// Python no se puede volver a arrancar en este proceso: se termina y Principal (o Android) lo vuelve a crear
		new Handler(Looper.getMainLooper()).post(() -> {
			stopSelf();
			android.os.Process.killProcess(android.os.Process.myPid());
		});
	}

	private void terminar() {
		sendBroadcast(new Intent(PARADA).setPackage(getPackageName()));
		stopForeground(STOP_FOREGROUND_REMOVE);
		stopSelf();
		// los hilos de Python no se pueden parar: fuera el proceso (después de que salga el aviso a Principal)
		new Handler(Looper.getMainLooper()).postDelayed(() -> android.os.Process.killProcess(android.os.Process.myPid()), 500);
	}

	private void primerPlano() {
		NotificationManager nm = getSystemService(NotificationManager.class);
		nm.createNotificationChannel(new NotificationChannel(CANAL, getString(R.string.canal), NotificationManager.IMPORTANCE_LOW));
		PendingIntent abrir = PendingIntent.getActivity(this, 0, new Intent(this, Principal.class),
				PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
		PendingIntent parar = PendingIntent.getService(this, 1, new Intent(this, Servidor.class).setAction(PARAR),
				PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
		Notification n = new Notification.Builder(this, CANAL)
				.setSmallIcon(R.drawable.ic_aviso)
				.setContentTitle(getString(R.string.app_name))
				.setContentText(getString(R.string.en_marcha))
				.setContentIntent(abrir)
				.setOngoing(true)
				.addAction(new Notification.Action.Builder(null, getString(R.string.parar), parar).build())
				.build();
		try {
			if (Build.VERSION.SDK_INT >= 34) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
			else startForeground(1, n);
		} catch (RuntimeException e) {
			// Android 12+ no deja pasar a primer plano desde segundo plano en algunos casos: sigue como servicio normal
			Log.w(TAG, "Sin primer plano", e);
		}
	}

	/** Mientras sube o baja algo (Python lo dice), que el móvil no se duerma del todo. */
	public static void despierto(boolean si) {
		Servidor s = yo;
		if (s == null || s.cerrojo == null) return;
		if (si) s.cerrojo.acquire(6 * 60 * 60 * 1000L);
		else if (s.cerrojo.isHeld()) s.cerrojo.release();
	}

	@Override
	public IBinder onBind(Intent intent) {
		return null;
	}
}
