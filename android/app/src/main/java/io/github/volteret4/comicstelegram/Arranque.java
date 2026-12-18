package io.github.volteret4.comicstelegram;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

import java.io.File;

/** Al encender el móvil (o actualizar la app), pone la web en marcha si en Ajustes está «Arrancar sola». */
public class Arranque extends BroadcastReceiver {
	@Override
	public void onReceive(Context c, Intent i) {
		String a = i.getAction();
		if (!Intent.ACTION_BOOT_COMPLETED.equals(a) && !Intent.ACTION_MY_PACKAGE_REPLACED.equals(a)) return;
		// lo escribe envio/arranque.py (siempre en la carpeta de datos de por defecto)
		if (new File(Servidor.datos(c), "arranque_android").exists()) Servidor.arrancar(c);
	}
}
