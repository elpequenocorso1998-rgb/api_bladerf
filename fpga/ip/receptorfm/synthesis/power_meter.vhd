-- power_meter.vhd
--
-- Mide potencia, pico y saturación de un flujo IQ dentro del FPGA.
--
-- POR QUÉ ES EL BLOQUE MÁS RENTABLE DE TODOS
-- ------------------------------------------
-- Para saber "¿hay algo en esta frecuencia?" hoy hay que traerse las muestras
-- por USB y calcular la potencia en el PC. Eso convierte cada barrido en un
-- problema de ancho de banda: 124 canales de GSM tardan 3-4 minutos, y el
-- USB está transportando megabytes que solo sirven para producir UN número
-- por canal.
--
-- Con este bloque el FPGA entrega ese número directamente. El barrido deja de
-- estar limitado por el USB y pasa a estarlo por la velocidad de retuneo del
-- AD9361, que es el límite físico real.
--
-- POR QUÉ TAMBIÉN CUENTA SATURACIÓN
-- ---------------------------------
-- En este proyecto la saturación ha causado el mismo fallo tres veces: con
-- DVB-T, con GSM y con FM. Y siempre con la misma firma desconcertante — las
-- señales MÁS fuertes son las que dejan de detectarse, porque el recorte
-- destruye justo la estructura (autocorrelación, tono puro) en la que se
-- apoya el detector. Medirlo en hardware, junto a la potencia y sobre las
-- MISMAS muestras, permite que el ajuste automático de ganancia decida con
-- un dato en vez de con una estimación hecha sobre otro bloque distinto.

library ieee;
    use ieee.std_logic_1164.all;
    use ieee.numeric_std.all;

entity power_meter is
    generic (
        SAMPLE_WIDTH : positive := 16;

        --! Anchura del acumulador. Debe aguantar
        --! WINDOW_MAX * 2 * (2^(SAMPLE_WIDTH-1))^2 sin desbordar.
        --! Con 16 bits de muestra y ventanas de hasta 2^20 muestras:
        --! 2^20 * 2 * 2^30 = 2^51 -> 52 bits. Se dejan 56 de margen.
        ACCUM_WIDTH  : positive := 56
    );
    port (
        clock         : in  std_logic;
        reset         : in  std_logic;

        --! Muestras por ventana de medida. El barrido usa ventanas cortas
        --! (respuesta rápida); el AGC, largas (medida estable).
        window_len    : in  unsigned(23 downto 0);

        --! Umbral por encima del cual una muestra se considera saturada.
        --! Se deja configurable porque el AD9361 entrega 12 bits alineados
        --! a la izquierda y el fondo de escala real depende del formato.
        clip_threshold: in  unsigned(SAMPLE_WIDTH-1 downto 0);

        in_i          : in  signed(SAMPLE_WIDTH-1 downto 0);
        in_q          : in  signed(SAMPLE_WIDTH-1 downto 0);
        in_valid      : in  std_logic;

        --! Suma de |I|^2 + |Q|^2 sobre la ventana. La conversión a dBFS se
        --! hace en el PC: un logaritmo en fabric no aporta nada y cuesta.
        power_sum     : out unsigned(ACCUM_WIDTH-1 downto 0);
        --! Mayor |I| o |Q| visto en la ventana.
        peak_mag      : out unsigned(SAMPLE_WIDTH-1 downto 0);
        --! Cuántas muestras superaron el umbral.
        clip_count    : out unsigned(23 downto 0);
        --! Pulso de un ciclo: los tres valores de arriba son válidos.
        result_valid  : out std_logic
    );
end entity;

architecture arch of power_meter is

    signal accum      : unsigned(ACCUM_WIDTH-1 downto 0) := (others => '0');
    signal peak       : unsigned(SAMPLE_WIDTH-1 downto 0) := (others => '0');
    signal clips      : unsigned(23 downto 0) := (others => '0');
    signal count      : unsigned(23 downto 0) := (others => '0');

    -- CAUCE DE ENTRADA
    -- ---------------
    -- Antes se hacia todo en un ciclo: dos safe_abs, dos multiplicaciones de
    -- 16x16, la suma de los cuadrados y el acumulado de ACCUM_WIDTH bits.
    -- Medido: 12,568 ns de camino combinacional contra un reloj RX de 8 ns.
    -- No cerraba timing.
    --
    -- Ahora la primera etapa calcula |I|, |Q|, |I|^2+|Q|^2, el candidato a
    -- pico y la marca de saturacion; la segunda acumula y lleva la ventana.
    -- La ventana la cuenta la SEGUNDA etapa, asi que la muestra que la cierra
    -- sigue entrando en el resultado: la semantica no cambia, solo el retardo.
    -- Etapa 0: magnitudes. Se registra ANTES de multiplicar porque el camino
    -- safe_abs -> multiplicacion 16x16 -> suma no cabia en un ciclo de 8 ns.
    signal s0_absi   : unsigned(SAMPLE_WIDTH-1 downto 0) := (others => '0');
    signal s0_absq   : unsigned(SAMPLE_WIDTH-1 downto 0) := (others => '0');
    signal s0_absmax : unsigned(SAMPLE_WIDTH-1 downto 0) := (others => '0');
    signal s0_clip   : std_logic := '0';
    signal s0_valid  : std_logic := '0';

    signal s1_sq     : unsigned(2*SAMPLE_WIDTH downto 0) := (others => '0');
    signal s1_absmax : unsigned(SAMPLE_WIDTH-1 downto 0) := (others => '0');
    signal s1_clip   : std_logic := '0';
    signal s1_valid  : std_logic := '0';

    --! |x| con cuidado: el negativo más negativo (-2^15) no tiene positivo
    --! representable en 16 bits, así que se satura a 2^15-1 en vez de dar la
    --! vuelta al signo (que es lo que haría un abs() ingenuo).
    function safe_abs(x : signed) return unsigned is
        constant W         : natural := x'length;
        constant MAX_POS_U : unsigned(W-1 downto 0) :=
            shift_left(to_unsigned(1, W), W-1) - 1;
        constant MAX_POS_S : signed(W downto 0) :=
            shift_left(to_signed(1, W+1), W-1) - 1;
        variable v : signed(W downto 0);
    begin
        v := abs(resize(x, W + 1));
        if v > MAX_POS_S then
            return MAX_POS_U;
        end if;
        return unsigned(resize(v, W));
    end function;

begin

    process(clock, reset)
        variable abs_i     : unsigned(SAMPLE_WIDTH-1 downto 0);
        variable abs_q     : unsigned(SAMPLE_WIDTH-1 downto 0);
        variable sq        : unsigned(2*SAMPLE_WIDTH downto 0);
        variable new_accum : unsigned(ACCUM_WIDTH-1 downto 0);
        variable new_peak  : unsigned(SAMPLE_WIDTH-1 downto 0);
        variable new_clips : unsigned(23 downto 0);
    begin
        if reset = '1' then
            accum        <= (others => '0');
            peak         <= (others => '0');
            clips        <= (others => '0');
            count        <= (others => '0');
            s0_absi      <= (others => '0');
            s0_absq      <= (others => '0');
            s0_absmax    <= (others => '0');
            s0_clip      <= '0';
            s0_valid     <= '0';
            s1_sq        <= (others => '0');
            s1_absmax    <= (others => '0');
            s1_clip      <= '0';
            s1_valid     <= '0';
            power_sum    <= (others => '0');
            peak_mag     <= (others => '0');
            clip_count   <= (others => '0');
            result_valid <= '0';

        elsif rising_edge(clock) then
            s0_valid     <= '0';
            s1_valid     <= '0';
            result_valid <= '0';

            -- --- Etapa 0: magnitudes, pico y saturacion ---
            if in_valid = '1' then
                abs_i := safe_abs(in_i);
                abs_q := safe_abs(in_q);

                s0_absi <= abs_i;
                s0_absq <= abs_q;

                if abs_i > abs_q then
                    s0_absmax <= abs_i;
                else
                    s0_absmax <= abs_q;
                end if;

                -- Umbral con >=: el valor exacto del umbral CUENTA como
                -- saturado. Con > se perderia justo el caso limite.
                if abs_i >= clip_threshold or abs_q >= clip_threshold then
                    s0_clip <= '1';
                else
                    s0_clip <= '0';
                end if;

                s0_valid <= '1';
            end if;

            -- --- Etapa 1: cuadrados y suma ---
            if s0_valid = '1' then
                sq := resize(s0_absi * s0_absi, sq'length)
                    + resize(s0_absq * s0_absq, sq'length);
                s1_sq     <= sq;
                s1_absmax <= s0_absmax;
                s1_clip   <= s0_clip;
                s1_valid  <= '1';
            end if;

            -- --- Etapa 2: acumulado y ventana ---
            -- Se calcula primero el estado que INCLUYE la muestra actual, y
            -- solo despues se decide si se publica o se acumula. Asi la
            -- muestra que cierra la ventana entra en el resultado en vez de
            -- perderse o contarse en la ventana siguiente.
            if s1_valid = '1' then
                new_accum := accum + resize(s1_sq, ACCUM_WIDTH);

                new_peak := peak;
                if s1_absmax > new_peak then
                    new_peak := s1_absmax;
                end if;

                new_clips := clips;
                if s1_clip = '1' then
                    new_clips := clips + 1;
                end if;

                if count >= window_len - 1 then
                    power_sum    <= new_accum;
                    peak_mag     <= new_peak;
                    clip_count   <= new_clips;
                    result_valid <= '1';

                    accum <= (others => '0');
                    peak  <= (others => '0');
                    clips <= (others => '0');
                    count <= (others => '0');
                else
                    accum <= new_accum;
                    peak  <= new_peak;
                    clips <= new_clips;
                    count <= count + 1;
                end if;
            end if;
        end if;
    end process;

end architecture;
