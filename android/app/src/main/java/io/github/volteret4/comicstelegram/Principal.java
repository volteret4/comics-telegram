package io.github.volteret4.comicstelegram;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.AlertDialog;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.webkit.HttpAuthHandler;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import androidx.activity.OnBackPressedCallback;
import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.content.ContextCompat;

import java.io.File;
import java.io.OutputStream;
import java.io.RandomAccessFile;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * La web en pantalla completa. Mientras no responde, enseña «Arrancando…» y, si se ha caído (al reiniciarse con la
 * configuración nueva), vuelve a arrancar el servicio. Los enlaces de fuera (t.me, Komga…) se abren en su app.
 */
public class Principal extends AppCompatActivity {
	private static final String WEB = "http://127.0.0.1:" + Servidor.PUERTO + "/";
	private final Handler hilo = new Handler(Looper.getMainLooper());
	private final ExecutorService red = Executors.newSingleThreadExecutor();
	private WebView web;
	private TextView aviso;
	private ScrollView marco;
	private SharedPreferences prefs;
	private boolean visible, parada, cargada;
	private int caidas;
	private ValueCallback<Uri[]> eligiendo;          // <input type="file"> de la web, esperando archivo
	private String porGuardar;                       // texto que la web quiere guardar (exportar la configuración)
	private ActivityResultLauncher<String[]> abrirArchivo;
	private ActivityResultLauncher<String> crearArchivo;

	private final BroadcastReceiver alPararse = new BroadcastReceiver() {
		@Override
		public void onReceive(Context c, Intent i) {
			parada = true;
			finishAndRemoveTask();
		}
	};

	@SuppressLint("SetJavaScriptEnabled")
	@Override
	protected void onCreate(Bundle guardado) {
		super.onCreate(guardado);
		prefs = getSharedPreferences("app", MODE_PRIVATE);

		web = new WebView(this);
		WebSettings s = web.getSettings();
		s.setJavaScriptEnabled(true);
		s.setDomStorageEnabled(true);
		s.setSupportMultipleWindows(false);       // window.open va por shouldOverrideUrlLoading
		s.setMediaPlaybackRequiresUserGesture(true);
		web.setWebChromeClient(new Cromo());               // alert() y confirm() de la web, y <input type="file">
		// solo carga la web local (lo de fuera se abre en su app): exportar la configuración pasa por aquí
		web.addJavascriptInterface(new Puente(), "ComicsAndroid");
		abrirArchivo = registerForActivityResult(new ActivityResultContracts.OpenDocument(), uri -> {
			if (eligiendo != null) eligiendo.onReceiveValue(uri == null ? null : new Uri[]{uri});
			eligiendo = null;
		});
		crearArchivo = registerForActivityResult(new ActivityResultContracts.CreateDocument("text/plain"), uri -> {
			String texto = porGuardar;
			porGuardar = null;
			if (uri == null || texto == null) return;
			try (OutputStream o = getContentResolver().openOutputStream(uri)) {
				o.write(texto.getBytes(StandardCharsets.UTF_8));
				android.widget.Toast.makeText(this, R.string.exportada, android.widget.Toast.LENGTH_LONG).show();
			} catch (Exception e) {
				android.widget.Toast.makeText(this, getString(R.string.no_exportada, e.getMessage()), android.widget.Toast.LENGTH_LONG).show();
			}
		});
		web.setWebViewClient(new Cliente());
		web.setVisibility(View.INVISIBLE);

		aviso = new TextView(this);
		aviso.setTextSize(16);
		aviso.setPadding(48, 48, 48, 48);
		aviso.setGravity(Gravity.CENTER_HORIZONTAL);
		aviso.setTextIsSelectable(true);
		aviso.setText(R.string.arrancando);
		marco = new ScrollView(this);
		marco.setFillViewport(true);
		LinearLayout caja = new LinearLayout(this);
		caja.setGravity(Gravity.CENTER);
		caja.addView(aviso);
		marco.addView(caja);

		FrameLayout raiz = new FrameLayout(this);
		raiz.setFitsSystemWindows(true);
		raiz.addView(web);
		raiz.addView(marco);
		setContentView(raiz);

		ContextCompat.registerReceiver(this, alPararse, new IntentFilter(Servidor.PARADA), ContextCompat.RECEIVER_NOT_EXPORTED);
		getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
			@Override
			public void handleOnBackPressed() {
				if (web.canGoBack()) web.goBack();
				else moveTaskToBack(true);      // la web sigue en marcha (servicio); el aviso la vuelve a abrir
			}
		});
		permisos();
	}

	@Override
	protected void onResume() {
		super.onResume();
		visible = true;
		parada = false;
		caidas = 0;
		Servidor.arrancar(this);
		vigilar();
	}

	@Override
	protected void onPause() {
		visible = false;
		super.onPause();
	}

	@Override
	protected void onDestroy() {
		unregisterReceiver(alPararse);
		red.shutdownNow();
		web.destroy();
		super.onDestroy();
	}

	// ------------------------------------------------------------------ ¿responde la web?
	private void vigilar() {
		if (!visible || parada) return;
		red.execute(() -> {
			boolean ok = responde();
			hilo.post(() -> {
				if (!visible || parada) return;
				if (ok) {
					caidas = 0;
					Servidor.fallo(this).delete();
					if (!cargada) {
						cargada = true;
						web.loadUrl(WEB);
					}
				} else {
					caidas++;
					String motivo = leer(Servidor.fallo(this));
					if (motivo != null) mostrarFallo(motivo);
					else if (cargada && caidas >= 3) {
						// se ha caído (reinicio por la configuración nueva, o Android la cerró): otra vez
						Servidor.arrancar(this);
						caidas = 0;
					}
				}
				hilo.postDelayed(this::vigilar, ok ? 3000 : 1000);
			});
		});
	}

	private static boolean responde() {
		try {
			HttpURLConnection c = (HttpURLConnection) new URL(WEB + "api/hola").openConnection();
			c.setConnectTimeout(1000);
			c.setReadTimeout(2000);
			int r = c.getResponseCode();
			c.disconnect();
			return r == 200;
		} catch (Exception e) {
			return false;
		}
	}

	private void mostrarFallo(String motivo) {
		web.setVisibility(View.INVISIBLE);
		marco.setVisibility(View.VISIBLE);
		String log = cola(new File(Servidor.datos(this), "web.log"), 4000);
		aviso.setGravity(Gravity.START);
		aviso.setText(getString(R.string.no_arranca, motivo, log == null ? "" : log));
	}

	private static String leer(File f) {
		try {
			return f.exists() ? new String(Files.readAllBytes(f.toPath()), StandardCharsets.UTF_8) : null;
		} catch (Exception e) {
			return null;
		}
	}

	private static String cola(File f, int bytes) {
		try (RandomAccessFile r = new RandomAccessFile(f, "r")) {
			long desde = Math.max(0, r.length() - bytes);
			byte[] b = new byte[(int) (r.length() - desde)];
			r.seek(desde);
			r.readFully(b);
			return new String(b, StandardCharsets.UTF_8);
		} catch (Exception e) {
			return null;
		}
	}

	// ------------------------------------------------------------------ la web
	private class Cromo extends WebChromeClient {
		@Override
		public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb, FileChooserParams p) {
			if (eligiendo != null) eligiendo.onReceiveValue(null);
			eligiendo = cb;
			try {
				abrirArchivo.launch(new String[]{"*/*"});
			} catch (Exception e) {
				eligiendo = null;
				return false;
			}
			return true;
		}
	}

	/** window.ComicsAndroid en la web. */
	private class Puente {
		@JavascriptInterface
		public void guardarArchivo(String nombre, String texto) {
			hilo.post(() -> {
				porGuardar = texto;
				crearArchivo.launch(nombre);
			});
		}
	}

	private class Cliente extends WebViewClient {
		@Override
		public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
			Uri u = r.getUrl();
			if ("127.0.0.1".equals(u.getHost()) || "localhost".equals(u.getHost())) return false;
			try {
				startActivity(new Intent(Intent.ACTION_VIEW, u));
			} catch (Exception ignorada) {
				// sin app para ese enlace
			}
			return true;
		}

		@Override
		public void onPageFinished(WebView v, String url) {
			if (!cargada) return;
			marco.setVisibility(View.GONE);
			web.setVisibility(View.VISIBLE);
			File f = new File(getFilesDir(), "aviso_web.txt");
			String motivo = leer(f);
			if (motivo != null) {
				f.delete();
				new AlertDialog.Builder(Principal.this).setTitle(R.string.revisa).setMessage(motivo)
						.setPositiveButton(android.R.string.ok, null).show();
			}
		}

		@Override
		public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
			if (!r.isForMainFrame()) return;
			// la web no está: «Arrancando…» y, cuando responda, se vuelve a cargar
			web.setVisibility(View.INVISIBLE);
			marco.setVisibility(View.VISIBLE);
			aviso.setGravity(Gravity.CENTER_HORIZONTAL);
			aviso.setText(R.string.arrancando);
			cargada = false;
		}

		@Override
		public void onReceivedHttpAuthRequest(WebView v, HttpAuthHandler h, String host, String reino) {
			// la web abierta a la red pide usuario y contraseña (también aquí)
			LinearLayout l = new LinearLayout(Principal.this);
			l.setOrientation(LinearLayout.VERTICAL);
			l.setPadding(48, 16, 48, 0);
			EditText usuario = new EditText(Principal.this);
			usuario.setHint(R.string.usuario);
			EditText clave = new EditText(Principal.this);
			clave.setHint(R.string.contrasena);
			clave.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD);
			l.addView(usuario);
			l.addView(clave);
			new AlertDialog.Builder(Principal.this)
					.setTitle(R.string.entrar)
					.setView(l)
					.setCancelable(false)
					.setPositiveButton(android.R.string.ok, (d, w) -> h.proceed(usuario.getText().toString(), clave.getText().toString()))
					.setNegativeButton(android.R.string.cancel, (d, w) -> h.cancel())
					.show();
		}
	}

	// ------------------------------------------------------------------ permisos, una vez
	private void permisos() {
		if (Build.VERSION.SDK_INT >= 33 && !prefs.getBoolean("avisos", false)
				&& checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
			prefs.edit().putBoolean("avisos", true).apply();
			requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
		}
		if (!prefs.getBoolean("archivos", false) && !tieneArchivos()) {
			new AlertDialog.Builder(this)
					.setTitle(R.string.archivos_t)
					.setMessage(R.string.archivos_m)
					.setPositiveButton(R.string.dar_acceso, (d, w) -> {
						prefs.edit().putBoolean("archivos", true).apply();
						pedirArchivos();
					})
					.setNegativeButton(R.string.ahora_no, (d, w) -> prefs.edit().putBoolean("archivos", true).apply())
					.setOnDismissListener(d -> bateria())
					.show();
		} else bateria();
	}

	private boolean tieneArchivos() {
		if (Build.VERSION.SDK_INT >= 30) return Environment.isExternalStorageManager();
		return checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED;
	}

	private void pedirArchivos() {
		if (Build.VERSION.SDK_INT >= 30) {
			try {
				startActivity(new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, Uri.parse("package:" + getPackageName())));
			} catch (Exception e) {
				startActivity(new Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION));
			}
		} else {
			requestPermissions(new String[]{Manifest.permission.READ_EXTERNAL_STORAGE, Manifest.permission.WRITE_EXTERNAL_STORAGE}, 2);
		}
	}

	@SuppressLint("BatteryLife")
	private void bateria() {
		PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
		if (prefs.getBoolean("bateria", false) || pm.isIgnoringBatteryOptimizations(getPackageName())) return;
		new AlertDialog.Builder(this)
				.setTitle(R.string.bateria_t)
				.setMessage(R.string.bateria_m)
				.setPositiveButton(R.string.vale, (d, w) -> {
					prefs.edit().putBoolean("bateria", true).apply();
					try {
						startActivity(new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:" + getPackageName())));
					} catch (Exception ignorada) {
						// algunos fabricantes no tienen esa pantalla
					}
				})
				.setNegativeButton(R.string.ahora_no, (d, w) -> prefs.edit().putBoolean("bateria", true).apply())
				.show();
	}
}
