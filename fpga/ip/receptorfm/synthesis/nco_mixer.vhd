-- nco_mixer.vhd
--
-- Mezclador complejo: traslada una señal en frecuencia dentro del FPGA,
-- multiplicándola por e^(j*2*pi*f*t) generado por el NCO de Nuand.
--
-- POR QUÉ IMPORTA MÁS DE LO QUE PARECE
-- ------------------------------------
-- Hoy, para cambiar de frecuencia hay que retunear el AD9361. Eso cuesta
-- milisegundos e implica esperar a que el sintetizador enganche y descartar
-- los primeros bloques. En un barrido de 124 canales de GSM, esa latencia
-- domina el tiempo total: la captura real son ~49 s de los 3-4 min que tarda.
--
-- Con el mezclador en el FPGA, dentro del ancho de banda ya capturado se
-- puede mover el canal SIN tocar la radio:
--   * Corrección fina de frecuencia (CFO) sin retunear.
--   * Saltar entre canales vecinos a coste cero.
--   * En TX, colocar la señal en un offset arbitrario dentro de la banda,
--     o generar varias portadoras a la vez sumando varios mezcladores.
--
-- Sirve igual en RX y en TX: es el mismo bloque, cambia solo dónde se
-- inserta y el signo de `dphase`.
--
-- ESCALA
-- ------
-- TRAMPA CLÁSICA, verificada con el modelo dorado (fpga/sim/
-- check_nco_mixer.py): el NCO de Nuand NO satura el Q15. Entra al CORDIC
-- con x=1234, y=0, y el CORDIC (12 etapas sin normalizacion de ganancia)
-- deja seno/coseno con amplitud maxima de ~2038 (6,2 % de fondo de escala).
-- Si se desplaza "a ciegas" 15 bits, la ganancia del mezclador queda en
-- 0,062 (-24 dB): la senal sale casi muerta y no da ningun error.
--
-- El desplazamiento correcto es 11: ganancia 2032/2^11 = 0,993 (-0,068 dB).

library ieee;
    use ieee.std_logic_1164.all;
    use ieee.numeric_std.all;

library work;
    use work.nco_p.all;
    use work.receptorfm_dsp_p.all;

entity nco_mixer is
    generic (
        --! Anchura de las muestras de entrada y salida.
        SAMPLE_WIDTH : positive := 16
    );
    port (
        clock      : in  std_logic;
        reset      : in  std_logic;

        --! Incremento de fase por muestra, en el mismo formato que espera el
        --! NCO de Nuand: fracción con signo de una vuelta completa. La vuelta
        --! completa del NCO de Nuand son 8192 pasos de fase (no 65536):
        --!   dphase = round(f_offset / f_sample * 8192)
        --! Un valor de 0 deja la señal donde está (mezclador transparente).
        dphase     : in  signed(15 downto 0);

        in_i       : in  signed(SAMPLE_WIDTH-1 downto 0);
        in_q       : in  signed(SAMPLE_WIDTH-1 downto 0);
        in_valid   : in  std_logic;

        out_i      : out signed(SAMPLE_WIDTH-1 downto 0);
        out_q      : out signed(SAMPLE_WIDTH-1 downto 0);
        out_valid  : out std_logic
    );
end entity;

architecture arch of nco_mixer is

    --! Desplazamiento de salida para compensar la amplitud real del NCO
    --! (~2032 = 2^11, no 2^15). Ver el bloque ESCALA del encabezado y
    --! fpga/sim/check_nco_mixer.py.
    constant SCALE_SHIFT : natural := 11;

    signal nco_in  : nco_input_t;
    signal nco_out : nco_output_t;

    -- Registro de la muestra de entrada para alinearla con la salida del NCO,
    -- que llega con la latencia del CORDIC.
    signal sample_i : signed(SAMPLE_WIDTH-1 downto 0) := (others => '0');
    signal sample_q : signed(SAMPLE_WIDTH-1 downto 0) := (others => '0');

    -- Cauce de salida: la multiplicacion compleja (cuatro productos y dos
    -- sumas) y luego el desplazamiento y la saturacion no caben en un ciclo
    -- de 8 ns. Se registra el producto en medio. Solo cambia el retardo: la
    -- secuencia de salida es la misma.
    signal prod_i_r : signed(SAMPLE_WIDTH + 16 downto 0) := (others => '0');
    signal prod_q_r : signed(SAMPLE_WIDTH + 16 downto 0) := (others => '0');
    signal prod_v   : std_logic := '0';

begin

    nco_in.dphase <= dphase;
    nco_in.valid  <= in_valid;

    U_nco : entity work.nco
        port map (
            clock   => clock,
            reset   => reset,
            inputs  => nco_in,
            outputs => nco_out
        );

    -- El NCO entrega su muestra con `valid`, así que se usa ese `valid` como
    -- referencia temporal y se guarda la entrada mientras tanto.
    capture : process(clock, reset)
    begin
        if reset = '1' then
            sample_i <= (others => '0');
            sample_q <= (others => '0');
        elsif rising_edge(clock) then
            if in_valid = '1' then
                sample_i <= in_i;
                sample_q <= in_q;
            end if;
        end if;
    end process;

    -- Multiplicación compleja:
    --   (I + jQ) * (cos + j*sin) = (I*cos - Q*sin) + j*(I*sin + Q*cos)
    mix : process(clock, reset)
        variable prod_i : signed(SAMPLE_WIDTH + 16 downto 0);
        variable prod_q : signed(SAMPLE_WIDTH + 16 downto 0);
    begin
        if reset = '1' then
            prod_i_r  <= (others => '0');
            prod_q_r  <= (others => '0');
            prod_v    <= '0';
            out_i     <= (others => '0');
            out_q     <= (others => '0');
            out_valid <= '0';
        elsif rising_edge(clock) then
            prod_v    <= '0';
            out_valid <= '0';

            -- Etapa 1: los cuatro productos y las dos sumas.
            if nco_out.valid = '1' then
                prod_i := resize(sample_i * nco_out.re, prod_i'length)
                        - resize(sample_q * nco_out.im, prod_i'length);
                prod_q := resize(sample_i * nco_out.im, prod_q'length)
                        + resize(sample_q * nco_out.re, prod_q'length);
                prod_i_r <= prod_i;
                prod_q_r <= prod_q;
                prod_v   <= '1';
            end if;

            -- Etapa 2: escala y saturacion.
            if prod_v = '1' then
                out_i     <= saturate(shift_right(prod_i_r, SCALE_SHIFT), SAMPLE_WIDTH);
                out_q     <= saturate(shift_right(prod_q_r, SCALE_SHIFT), SAMPLE_WIDTH);
                out_valid <= '1';
            end if;
        end if;
    end process;

end architecture;
