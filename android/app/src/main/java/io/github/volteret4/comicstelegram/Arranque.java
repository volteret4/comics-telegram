package io.github.volteret4.comicstelegram;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

import java.io.File;

/**
 * Al encender el móvil (o actualizar la app), pone la web en marcha si en Ajustes está «Siempre en marcha», y vuelve a
 * poner la alarma de «Sincronizar cada X horas». Cuando suena la alarma (SINCRONIZAR), arranca la web para
 * sincronizar: lee los canales, baja lo del vigilante y se para sola (envio/app.py).
 */
public class Arranque extends BroadcastReceiver {
	@Override
	public void onReceive(Context c, Intent i) {
		String a = i.getAction();
		if (Servidor.SINCRONIZAR.equals(a)) {
			Servidor.programar(c);          // la siguiente
			Servidor.sincronizar(c);
			return;
		}
		if (!Intent.ACTION_BOOT_COMPLETED.equals(a) && !Intent.ACTION_MY_PACKAGE_REPLACED.equals(a)) return;
		// lo escribe envio/arranque.py (siempre en la carpeta de datos de por defecto)
		if (new File(Servidor.datos(c), "arranque_android").exists()) Servidor.arrancar(c);
		Servidor.programar(c);
	}
}
