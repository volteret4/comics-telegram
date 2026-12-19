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
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.DocumentsContract;
import android.provider.Settings;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.ForegroundColorSpan;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.Menu;
import android.view.MenuItem;
import android.view.View;
import android.view.ViewGroup;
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
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.EdgeToEdge;
import androidx.activity.OnBackPressedCallback;
import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.content.ContextCompat;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;

import com.google.android.material.appbar.MaterialToolbar;
import com.google.android.material.bottomnavigation.BottomNavigationView;
import com.google.android.material.card.MaterialCardView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.OutputStream;
import java.io.RandomAccessFile;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.Collections;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * La app: barra de arriba y pestañas (flotando abajo) nativas, y cada página de la web (Enviar, Recibir, Galería,
 * Cola, Ajustes) en su propio WebView, que se queda donde estaba al cambiar de pestaña. Dentro de la app, la web
 * esconde su cabecera (html.app, estilo.css) y cuenta a la app lo que había en ella (título, estado de Telegram,
 * botones, si hay que volver atrás): ESCUCHA, abajo.
 *
 * Mientras la web no responde, enseña «Arrancando…» y, si se ha caído (al reiniciarse con la configuración nueva),
 * vuelve a arrancar el servicio. Los enlaces de fuera (t.me, Komga…) se abren en su app.
 */
public class Principal extends AppCompatActivity {
	static final String PESTANA = "pestana";           // extra del Intent: la página que abrir («/cola»)
	private static final String ORIGEN = "http://127.0.0.1:" + Servidor.PUERTO;
	private static final String[] RUTAS = {"/", "/recibir", "/galeria", "/cola", "/configurar"};
	private static final int[] IDS = {R.id.p_enviar, R.id.p_recibir, R.id.p_galeria, R.id.p_cola, R.id.p_ajustes};
	private static final int[] NOMBRES = {R.string.p_enviar, R.string.p_recibir, R.string.p_galeria, R.string.p_cola, R.string.p_ajustes};
	private static final int AJUSTES = 4;

	/**
	 * Se carga en cada página antes que ella: marca html.app y, cada vez que cambia la cabecera escondida de la web,
	 * se la cuenta a la app (ComicsAndroid.cabecera): título, el estado de Telegram (#tg), sus botones, si hay que
	 * enseñar la flecha de atrás (#volver, el «← Ajustes» o «← Atrás» de Ajustes, o algo abierto con historia) y si
	 * la página quiere las pestañas (en la bienvenida, no).
	 */
	private static final String ESCUCHA = "(function(){" +
			"if(window.__app)return;window.__app=1;" +
			"var h=document.documentElement;h.classList.add('app');" +
			"try{h.style.setProperty('--abajo',ComicsAndroid.abajo()+'px');}catch(e){}" +
			"var antes='',pend=0;" +
			"function vis(el,hasta){if(!el)return false;for(var e=el;e&&e!==hasta&&e!==document.body;e=e.parentElement){" +
			"if(e.hidden)return false;var c=getComputedStyle(e);if(c.display==='none'||c.visibility==='hidden')return false;}return true;}" +
			"function informar(){pend=0;var cab=document.querySelector('header');if(!cab||!document.body)return;" +
			"var tg=document.getElementById('tg'),nav=cab.querySelector('nav.paginas'),h1=cab.querySelector('h1');" +
			"var atras=vis(document.getElementById('volver'),cab)?'volver':vis(document.getElementById('atras'))?'atras':" +
			"(location.hash.length>1&&history.state)?'@historia':'';" +
			"var acc=[];cab.querySelectorAll('button').forEach(function(b){if(b.id&&b.id!=='volver'&&vis(b,cab))" +
			"acc.push({id:b.id,texto:b.textContent.trim(),titulo:b.title||'',no:b.disabled});});" +
			"var e={titulo:h1?h1.textContent.trim():'',estado:tg&&vis(tg,cab)?tg.textContent.trim():''," +
			"ok:tg?(tg.classList.contains('ok')?1:tg.classList.contains('mal')?-1:0):0," +
			"pulsable:!!(tg&&tg.getAttribute('role')==='button'),atras:atras,nav:!nav||!nav.hidden,acciones:acc};" +
			"var j=JSON.stringify(e);if(j!==antes){antes=j;ComicsAndroid.cabecera(j);}}" +
			"function pronto(){if(!pend)pend=setTimeout(informar,60);}" +
			"function empezar(){informar();new MutationObserver(pronto).observe(document.body," +
			"{subtree:true,childList:true,attributes:true,characterData:true});addEventListener('popstate',pronto);}" +
			"if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',empezar);else empezar();" +
			"window.__pulsar=function(id){var b=document.getElementById(id);if(b)b.click();};" +
			"})();";

	private final Handler hilo = new Handler(Looper.getMainLooper());
	private final ExecutorService red = Executors.newSingleThreadExecutor();
	private final Pestana[] pestanas = new Pestana[RUTAS.length];
	private int actual = -1;
	private SharedPreferences prefs;
	private View raiz, marco, girando;
	private TextView aviso;
	private FrameLayout paginas;
	private MaterialToolbar barra;
	private MaterialCardView flotante;
	private BottomNavigationView abajo;
	private boolean visible, parada, lista, caida, haCargado, teclado;
	private int caidas;
	private volatile int abajoDp;
	private boolean abajoVisible;
	private ValueCallback<Uri[]> eligiendo;          // <input type="file"> de la web, esperando archivo
	private Pestana eligiendoCarpeta;                // la página que espera una carpeta (explorador.js)
	private String porGuardar;                       // texto que la web quiere guardar (exportar la configuración)
	private ActivityResultLauncher<String[]> abrirArchivo;
	private ActivityResultLauncher<String> crearArchivo;
	private ActivityResultLauncher<Uri> elegirCarpeta;

	private final BroadcastReceiver alPararse = new BroadcastReceiver() {
		@Override
		public void onReceive(Context c, Intent i) {
			parada = true;
			finishAndRemoveTask();
		}
	};

	/** Una pestaña: su WebView (dentro de «tirar para recargar») y lo último que contó su página. */
	private class Pestana {
		final int i;
		final SwipeRefreshLayout tirar;
		final WebView web;
		boolean cargada, fallida;
		String ruta;
		JSONObject cab = new JSONObject();

		Pestana(int i) {
			this.i = i;
			web = nuevaWeb(this);
			tirar = new SwipeRefreshLayout(Principal.this);
			tirar.addView(web, new ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
			tirar.setColorSchemeColors(ContextCompat.getColor(Principal.this, R.color.acento));
			tirar.setProgressBackgroundColorSchemeColor(ContextCompat.getColor(Principal.this, R.color.panel));
			tirar.setOnChildScrollUpCallback((padre, hijo) -> web.getScrollY() > 0);
			tirar.setOnRefreshListener(web::reload);
			tirar.setEnabled(i != AJUSTES);          // recargar Ajustes perdería lo que se está escribiendo
			tirar.setVisibility(View.GONE);
			paginas.addView(tirar, new FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
		}

		boolean nav() {
			return cab.optBoolean("nav", true);
		}
	}

	@Override
	protected void onCreate(Bundle guardado) {
		EdgeToEdge.enable(this);
		super.onCreate(guardado);
		prefs = getSharedPreferences("app", MODE_PRIVATE);
		setContentView(R.layout.principal);
		raiz = findViewById(R.id.raiz);
		marco = findViewById(R.id.marco);
		girando = findViewById(R.id.girando);
		aviso = findViewById(R.id.aviso);
		paginas = findViewById(R.id.paginas);
		barra = findViewById(R.id.barra);
		flotante = findViewById(R.id.flotante);
		abajo = findViewById(R.id.abajo);

		barra.setTitle(R.string.app_name);
		barra.setNavigationContentDescription(R.string.atras);
		barra.setNavigationOnClickListener(v -> atras());
		barra.setOnClickListener(v -> {         // el estado de Telegram (en Enviar: elegir adónde se envía)
			Pestana p = pestana();
			if (p != null && p.cab.optBoolean("pulsable")) pulsar(p, "tg");
		});
		flotante.setVisibility(View.GONE);
		abajo.setOnItemSelectedListener(item -> {
			mostrar(indice(item.getItemId()));
			return true;
		});
		abajo.setOnItemReselectedListener(item -> {     // otra vez la misma pestaña: arriba del todo
			Pestana p = pestana();
			if (p != null) p.web.evaluateJavascript("scrollTo({top:0,behavior:'smooth'})", null);
		});
		bordes();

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
				Toast.makeText(this, R.string.exportada, Toast.LENGTH_LONG).show();
			} catch (Exception e) {
				Toast.makeText(this, getString(R.string.no_exportada, e.getMessage()), Toast.LENGTH_LONG).show();
			}
		});
		elegirCarpeta = registerForActivityResult(new ActivityResultContracts.OpenDocumentTree(), uri -> {
			Pestana p = eligiendoCarpeta;
			eligiendoCarpeta = null;
			if (p == null) return;
			String ruta = rutaDe(uri);
			if (uri != null && ruta == null) Toast.makeText(this, R.string.carpeta_rara, Toast.LENGTH_LONG).show();
			p.web.evaluateJavascript("window.__carpetaElegida&&__carpetaElegida(" + (ruta == null ? "null" : JSONObject.quote(ruta)) + ")", null);
		});

		ContextCompat.registerReceiver(this, alPararse, new IntentFilter(Servidor.PARADA), ContextCompat.RECEIVER_NOT_EXPORTED);
		getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
			@Override
			public void handleOnBackPressed() {
				atras();
			}
		});

		int inicial = Math.max(0, Math.min(RUTAS.length - 1, prefs.getInt("pestana", 0)));
		int pedida = indice(getIntent());
		seleccionar(pedida >= 0 ? pedida : inicial);
		permisos();
	}

	@Override
	protected void onNewIntent(Intent intent) {
		super.onNewIntent(intent);
		int i = indice(intent);
		if (i >= 0) seleccionar(i);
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
		if (actual >= 0) prefs.edit().putInt("pestana", actual).apply();
		super.onPause();
	}

	@Override
	protected void onDestroy() {
		unregisterReceiver(alPararse);
		red.shutdownNow();
		for (Pestana p : pestanas) if (p != null) p.web.destroy();
		super.onDestroy();
	}

	// ------------------------------------------------------------------ pestañas
	private Pestana pestana() {
		return actual >= 0 ? pestanas[actual] : null;
	}

	private static int indice(int id) {
		for (int i = 0; i < IDS.length; i++) if (IDS[i] == id) return i;
		return 0;
	}

	private static int indice(Intent intent) {
		String ruta = intent == null ? null : intent.getStringExtra(PESTANA);
		return ruta == null ? -1 : deRuta(ruta);
	}

	/** La pestaña de una ruta de la web; -1 si no es ninguna (/api/…, /static/…). */
	private static int deRuta(String ruta) {
		if (ruta == null) return -1;
		if (ruta.isEmpty() || ruta.equals("/")) return 0;
		if (ruta.startsWith("/configurar")) return AJUSTES;
		for (int i = 1; i < RUTAS.length; i++) if (ruta.equals(RUTAS[i]) || ruta.equals(RUTAS[i] + "/")) return i;
		return -1;
	}

	private static boolean local(Uri u) {
		return u != null && ("127.0.0.1".equals(u.getHost()) || "localhost".equals(u.getHost()));
	}

	/** Marca la pestaña en la barra de abajo (y la enseña). */
	private void seleccionar(int i) {
		MenuItem m = abajo.getMenu().findItem(IDS[i]);
		if (m != null && !m.isVisible()) m.setVisible(true);
		if (abajo.getSelectedItemId() == IDS[i]) mostrar(i);
		else abajo.setSelectedItemId(IDS[i]);
	}

	private void mostrar(int i) {
		if (pestanas[i] == null) pestanas[i] = new Pestana(i);
		for (Pestana p : pestanas) {
			if (p == null) continue;
			boolean esta = p.i == i;
			if (esta == (p.tirar.getVisibility() == View.VISIBLE)) continue;
			p.tirar.setVisibility(esta ? View.VISIBLE : View.GONE);
			if (esta) p.web.onResume();
			else p.web.onPause();
		}
		if (actual != i && actual >= 0) abajo.performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK);
		actual = i;
		Pestana p = pestanas[i];
		if (lista && !p.cargada) cargar(p, ORIGEN + RUTAS[i]);
		marco.setVisibility(lista && !p.fallida ? View.GONE : View.VISIBLE);
		cabecera(p);
	}

	private void cargar(Pestana p, String url) {
		p.cargada = true;
		p.fallida = false;
		p.web.loadUrl(url);
	}

	/** Un enlace de una página a otra (Galería → «Enviar a Telegram…»): a su pestaña, con esa dirección. */
	private void irA(int i, String url) {
		if (pestanas[i] == null) pestanas[i] = new Pestana(i);
		Pestana q = pestanas[i];
		Uri antes = q.web.getUrl() == null ? null : Uri.parse(q.web.getUrl());
		if (q.cargada && antes != null && local(antes) && deRuta(antes.getPath()) == i) {
			// la misma página con otro #: cambiar la dirección y volver a cargarla (la página lee el # al empezar)
			q.web.evaluateJavascript("location.replace(" + JSONObject.quote(url) + ");location.reload();", null);
		} else if (lista) cargar(q, url);
		seleccionar(i);
	}

	/**
	 * La web se ha reiniciado con la configuración nueva y Ajustes manda a la pestaña destino: todo lo cargado está
	 * viejo. Ajustes se ha quedado en «Reiniciando la app…» (y las otras, con los modos de antes): se recargan al
	 * volver a verlas. Sin esto, si la caída se notó con Ajustes delante, Ajustes no se recargaba nunca.
	 */
	private void reiniciada(int destino) {
		Menu m = abajo.getMenu();
		for (int id : IDS) m.findItem(id).setVisible(true);     // los modos pueden haber cambiado
		for (Pestana q : pestanas) {
			if (q == null || q.i == destino) continue;
			q.cargada = false;
			q.ruta = "";                        // al cargarse de nuevo, atrás no vuelve a la página vieja
			hilo.post(() -> q.web.loadUrl("about:blank"));     // fuera de shouldOverrideUrlLoading
		}
	}

	private void pulsar(Pestana p, String id) {
		p.web.evaluateJavascript("window.__pulsar&&__pulsar(" + JSONObject.quote(id) + ")", null);
	}

	private void atras() {
		Pestana p = pestana();
		if (p != null && lista) {
			String a = p.cab.optString("atras");
			if (a.equals("@historia") && p.web.canGoBack()) {
				p.web.goBack();
				return;
			}
			if (!a.isEmpty() && !a.startsWith("@")) {
				pulsar(p, a);
				return;
			}
			if (p.web.canGoBack()) {
				p.web.goBack();
				return;
			}
			int inicio = primeraVisible();
			if (actual != inicio && p.nav()) {
				seleccionar(inicio);
				return;
			}
		}
		moveTaskToBack(true);      // la web sigue en marcha (servicio); el aviso la vuelve a abrir
	}

	private int primeraVisible() {
		Menu m = abajo.getMenu();
		for (int i = 0; i < IDS.length; i++) if (m.findItem(IDS[i]).isVisible()) return i;
		return 0;
	}

	// ------------------------------------------------------------------ barra de arriba y de abajo
	/** La barra de arriba con lo que contó la página: título, estado de Telegram, sus botones y la flecha de atrás. */
	private void cabecera(Pestana p) {
		JSONObject c = p.cab;
		boolean bienvenida = !p.nav();
		barra.setTitle(bienvenida ? getString(R.string.app_name) : getString(NOMBRES[p.i]));
		String estado = c.optString("estado");
		if (estado.isEmpty()) barra.setSubtitle(null);
		else {
			int ok = c.optInt("ok");
			SpannableStringBuilder s = new SpannableStringBuilder();
			if (ok != 0) {
				s.append("● ");
				s.setSpan(new ForegroundColorSpan(ok > 0 ? Color.rgb(0x22, 0xA8, 0x55) : Color.rgb(0xDC, 0x26, 0x26)), 0, 1, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
			}
			s.append(estado);
			if (c.optBoolean("pulsable")) s.append("  ▾");
			barra.setSubtitle(s);
		}
		barra.setNavigationIcon(c.optString("atras").isEmpty() || !lista ? null : ContextCompat.getDrawable(this, R.drawable.ic_atras));
		Menu m = barra.getMenu();
		m.clear();
		JSONArray acc = c.optJSONArray("acciones");
		for (int k = 0; acc != null && k < acc.length(); k++) {
			JSONObject a = acc.optJSONObject(k);
			if (a == null) continue;
			String texto = a.optString("texto"), titulo = a.optString("titulo");
			boolean recargar = texto.equals("↻");
			MenuItem item = m.add(Menu.NONE, k + 1, k, recargar ? (titulo.isEmpty() ? texto : titulo) : texto);
			if (recargar) item.setIcon(R.drawable.ic_recargar);
			item.setShowAsAction(MenuItem.SHOW_AS_ACTION_ALWAYS);
			item.setEnabled(!a.optBoolean("no"));
			if (!titulo.isEmpty()) item.setContentDescription(titulo);
			String id = a.optString("id");
			item.setOnMenuItemClickListener(x -> {
				pulsar(p, id);
				return true;
			});
		}
		abajo();
	}

	/** Las pestañas flotan abajo salvo con el teclado abierto o en la bienvenida; la web deja ese hueco (--abajo). */
	private void abajo() {
		Pestana p = pestana();
		boolean ver = lista && p != null && p.nav() && !p.fallida && !teclado;
		if (ver != abajoVisible) {
			abajoVisible = ver;
			flotante.animate().cancel();
			if (ver) {
				flotante.setVisibility(View.VISIBLE);
				flotante.animate().translationY(0).alpha(1).setDuration(180).start();
			} else {
				float baja = flotante.getHeight() + ((ViewGroup.MarginLayoutParams) flotante.getLayoutParams()).bottomMargin;
				flotante.animate().translationY(baja).alpha(0).setDuration(150)
						.withEndAction(() -> { if (!abajoVisible) flotante.setVisibility(View.GONE); }).start();
			}
		}
		flotante.post(() -> {
			int px = abajoVisible && flotante.getVisibility() == View.VISIBLE ? raiz.getHeight() - flotante.getTop() : 0;
			int dp = px > 0 ? Math.round(px / getResources().getDisplayMetrics().density) + 8 : 0;
			if (dp == abajoDp) return;
			abajoDp = dp;
			for (Pestana q : pestanas)
				if (q != null) q.web.evaluateJavascript("document.documentElement.style.setProperty('--abajo','" + dp + "px')", null);
		});
	}

	/** De borde a borde: la barra de arriba bajo la de estado, las pestañas sobre la de navegación, el teclado. */
	private void bordes() {
		ViewCompat.setOnApplyWindowInsetsListener(raiz, (v, ins) -> {
			Insets b = ins.getInsets(WindowInsetsCompat.Type.systemBars() | WindowInsetsCompat.Type.displayCutout());
			Insets ime = ins.getInsets(WindowInsetsCompat.Type.ime());
			barra.setPadding(b.left, b.top, b.right, 0);
			paginas.setPadding(b.left, 0, b.right, ime.bottom);
			marco.setPadding(b.left, b.top, b.right, b.bottom);
			int dp16 = Math.round(16 * getResources().getDisplayMetrics().density);
			ViewGroup.MarginLayoutParams lp = (ViewGroup.MarginLayoutParams) flotante.getLayoutParams();
			lp.leftMargin = dp16 + b.left;
			lp.rightMargin = dp16 + b.right;
			lp.bottomMargin = Math.round(12 * getResources().getDisplayMetrics().density) + b.bottom;
			flotante.setLayoutParams(lp);
			teclado = ime.bottom > b.bottom;
			abajo();
			return WindowInsetsCompat.CONSUMED;
		});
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
					if (!lista) arrancada();
				} else {
					caidas++;
					String motivo = leer(Servidor.fallo(this));
					if (motivo != null) mostrarFallo(motivo);
					else if (lista && caidas >= 2) {
						// se ha caído (reinicio por la configuración nueva, o Android la cerró): todo lo cargado está viejo
						lista = false;
						caida = true;
					}
					if (haCargado && caidas >= 3) {
						Servidor.arrancar(this);
						caidas = 0;
					}
				}
				hilo.postDelayed(this::vigilar, ok ? 3000 : 1000);
			});
		});
	}

	/** La web responde: la primera vez, o otra vez tras caerse (entonces las otras pestañas se recargan al verlas). */
	private void arrancada() {
		lista = true;
		haCargado = true;
		if (caida) {
			caida = false;
			Menu m = abajo.getMenu();
			for (int id : IDS) m.findItem(id).setVisible(true);     // los modos pueden haber cambiado
			for (Pestana p : pestanas) {
				// la de delante ya se arregla sola (Ajustes espera al reinicio y sigue), salvo si se quedó sin página
				if (p != null && (p.i != actual || p.fallida)) p.cargada = false;
			}
		}
		Pestana p = pestana();
		if (p != null) {
			if (!p.cargada) cargar(p, ORIGEN + RUTAS[p.i]);
			else marco.setVisibility(View.GONE);
		}
		abajo();
	}

	private static boolean responde() {
		try {
			HttpURLConnection c = (HttpURLConnection) new URL(ORIGEN + "/api/hola").openConnection();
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
		marco.setVisibility(View.VISIBLE);
		girando.setVisibility(View.GONE);
		String log = cola(new File(Servidor.datos(this), "web.log"), 4000);
		aviso.setGravity(Gravity.START);
		aviso.setText(getString(R.string.no_arranca, motivo, log == null ? "" : log));
	}

	private void mostrarArrancando() {
		marco.setVisibility(View.VISIBLE);
		girando.setVisibility(View.VISIBLE);
		aviso.setGravity(Gravity.CENTER_HORIZONTAL);
		aviso.setText(R.string.arrancando);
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
	@SuppressLint("SetJavaScriptEnabled")
	private WebView nuevaWeb(Pestana p) {
		WebView w = new WebView(this);
		w.setBackgroundColor(ContextCompat.getColor(this, R.color.fondo));
		WebSettings s = w.getSettings();
		s.setJavaScriptEnabled(true);
		s.setDomStorageEnabled(true);
		s.setSupportMultipleWindows(false);       // window.open va por shouldOverrideUrlLoading
		s.setMediaPlaybackRequiresUserGesture(true);
		s.setSupportZoom(false);
		s.setBuiltInZoomControls(false);
		w.setWebChromeClient(new Cromo());               // alert() y confirm() de la web, y <input type="file">
		// solo carga la web local (lo de fuera se abre en su app): exportar la configuración pasa por aquí
		w.addJavascriptInterface(new Puente(p), "ComicsAndroid");
		if (WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT))
			WebViewCompat.addDocumentStartJavaScript(w, ESCUCHA, Collections.singleton(ORIGEN));
		w.setWebViewClient(new Cliente(p));
		return w;
	}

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

	/** window.ComicsAndroid en cada página. */
	private class Puente {
		private final Pestana p;

		Puente(Pestana p) {
			this.p = p;
		}

		@JavascriptInterface
		public void guardarArchivo(String nombre, String texto) {
			hilo.post(() -> {
				porGuardar = texto;
				crearArchivo.launch(nombre);
			});
		}

		@JavascriptInterface
		public void cabecera(String json) {
			hilo.post(() -> {
				try {
					p.cab = new JSONObject(json);
				} catch (Exception e) {
					return;
				}
				if (p.i == actual) Principal.this.cabecera(p);
			});
		}

		@JavascriptInterface
		public int abajo() {
			return abajoDp;
		}

		/** explorador.js: el selector de carpetas de Android; contesta con window.__carpetaElegida(ruta|null). */
		@JavascriptInterface
		public void elegirCarpeta() {
			hilo.post(() -> {
				eligiendoCarpeta = p;
				try {
					elegirCarpeta.launch(null);
				} catch (Exception e) {
					eligiendoCarpeta = null;
					p.web.evaluateJavascript("window.__carpetaElegida&&__carpetaElegida(null)", null);
				}
			});
		}
	}

	/** La ruta de una carpeta elegida con el selector de Android (memoria interna o tarjeta), o null. */
	private static String rutaDe(Uri u) {
		if (u == null) return null;
		try {
			String id = DocumentsContract.getTreeDocumentId(u);
			int c = id.indexOf(':');
			String vol = c < 0 ? id : id.substring(0, c), resto = c < 0 ? "" : id.substring(c + 1);
			if ("raw".equals(vol)) return resto;                    // Descargas, a veces
			if (!"com.android.externalstorage.documents".equals(u.getAuthority())) return null;
			String base = "primary".equalsIgnoreCase(vol) ? Environment.getExternalStorageDirectory().getPath() : "/storage/" + vol;
			return resto.isEmpty() ? base : base + "/" + resto;
		} catch (Exception e) {
			return null;
		}
	}

	private class Cliente extends WebViewClient {
		private final Pestana p;

		Cliente(Pestana p) {
			this.p = p;
		}

		@Override
		public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
			Uri u = r.getUrl();
			if (!local(u)) {
				try {
					startActivity(new Intent(Intent.ACTION_VIEW, u));
				} catch (Exception ignorada) {
					// sin app para ese enlace
				}
				return true;
			}
			if (!r.isForMainFrame() || r.isRedirect()) return false;
			int i = deRuta(u.getPath());
			if (i < 0 || i == p.i) return false;
			if (p.i == AJUSTES) reiniciada(i);   // Ajustes solo se va a otra página tras guardar y reiniciarse
			irA(i, u.toString());          // otra página: en su pestaña
			return true;
		}

		@Override
		public void onPageStarted(WebView v, String url, android.graphics.Bitmap icono) {
			if (!WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT) && local(Uri.parse(url)))
				v.evaluateJavascript(ESCUCHA, null);
		}

		@Override
		public void onPageFinished(WebView v, String url) {
			p.tirar.setRefreshing(false);
			Uri u = Uri.parse(url);
			if (!local(u) || p.fallida) return;
			if (!WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)) v.evaluateJavascript(ESCUCHA, null);
			String ruta = u.getPath();
			int i = deRuta(ruta);
			if (i >= 0 && i != p.i && i != AJUSTES) {
				// la web la ha mandado a otra página: esta no está en los modos elegidos (p. ej. solo Recibir)
				abajo.getMenu().findItem(IDS[p.i]).setVisible(false);
				p.cargada = false;
				v.loadUrl("about:blank");
				if (p.i == actual) irA(i, url);
				return;
			}
			if (ruta != null && !ruta.equals(p.ruta)) {      // otra página en esta pestaña: atrás no vuelve a la de antes
				if (p.ruta != null) v.clearHistory();
				p.ruta = ruta;
			}
			if (p.i == actual) marco.setVisibility(View.GONE);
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
			p.fallida = true;
			p.cargada = false;
			p.ruta = null;
			lista = false;
			caida = true;
			if (p.i == actual) {
				mostrarArrancando();
				abajo();
			}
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
